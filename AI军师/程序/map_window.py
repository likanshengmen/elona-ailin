# -*- coding: utf-8 -*-
"""艾琳的世界地图窗口：彩色实景缩略图、地标、主角/艾琳位置与主路行程。"""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageTk

import world_map
# 与记忆簿、性格表共用同一套自绘件：像素小牌、点阵线、四角括号、墨绿细滚动条。
from memory_ui import DarkScroll, _btn, _dotted_line, pixel_corners, PX_SPARK


REGION_ORDER = ("4", "44", "70")
# 需求定的配色：主角绿、城镇蓝、主线红实心、支线橙红空心、随机地城紫。
KIND_STYLE = {
    "town": ("#4d9dff", "城镇"),
    "home": ("#ffd166", "家"),
    "main": ("#ff4d4d", "主线地城"),
    "side": ("#ff8a4d", "支线地城"),
    "random": ("#b07cff", "随机地城"),
}
SAFE_BG = "#0c1618"
PALE = "#eef5f4"
HOVER_BG = "#101c1e"


class WorldMapWindow:
    """独立的非模态世界地图窗口；只读资料与状态，不写文件。"""

    def __init__(self, parent, state=None, palette=None, fonts=None, title_suffix=""):
        self.parent = parent
        self.top = tk.Toplevel(parent)
        self.top.title("艾琳的世界地图" + (" · " + title_suffix if title_suffix else ""))
        self.top.configure(bg=SAFE_BG)
        self._palette = dict(
            bg="#0d1413", panel="#17211f", panel2="#1e2a28", panel3="#273533",
            line="#384a46", gold="#e8c07c", gold_soft="#c9a86c", text="#e9efec",
            muted="#9aaba7", dim="#70837f", teal="#74d6c1", blue="#84c3dc",
            rose="#ef8f9c", green="#7fe08f",
        )
        if palette:
            self._palette.update(palette)
        self._font = fonts[0] if fonts else "Microsoft YaHei UI"
        self._font_t = fonts[1] if fonts and len(fonts) > 1 else self._font
        self._closed = False
        self._state = dict(state) if isinstance(state, dict) else None
        self._opened_once = False
        self._region = "4"
        starter = world_map.region_for_state(self._state)
        if str(starter) in REGION_ORDER:
            self._region = str(starter)
        self._selected_id = None
        self._auto_fit = True
        self._scale = 0.45
        self._display = world_map.display_config()
        self._map_photo = None
        self._map_photo_key = None
        self._pil_cache = {}
        self._fit_job = None
        self._render_pending = False
        self._drag_start = None
        self._drag_moved = False
        self._site_buttons = {}
        self._sites = []
        self._occupied = []
        self._map_origin = (0, 0)
        self._route_plan = None
        self._hint_win = None
        self._hint_label = None
        self._hint_text = ""
        self._build_window()
        self._build_ui()
        self._refresh_region_buttons()
        self._populate_site_list()
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.top.bind("<Escape>", lambda _e: self.close())
        self.top.after(80, self._initial_layout)

    # ------------------------------------------------------------------ style
    def _c(self, key):
        return self._palette.get(key, SAFE_BG)

    def _build_window(self):
        sw = self.top.winfo_screenwidth()
        sh = self.top.winfo_screenheight()
        w = min(1500, max(980, sw - 100))
        h = min(930, max(660, sh - 110))
        w = min(w, sw - 24)
        h = min(h, sh - 64)
        try:
            px = int(self.parent.winfo_rootx())
            py = int(self.parent.winfo_rooty())
            x = max(0, min(sw - w, px - w - 18 if px > w + 20 else px + 32))
            y = max(0, min(sh - h - 36, py + 42))
        except Exception:
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
        self.top.geometry(f"{w}x{h}+{x}+{y}")
        self.top.minsize(min(980, sw - 20), min(660, sh - 60))
        try:
            self.top.transient(self.parent)
        except tk.TclError:
            pass

    def _card(self, parent, title, sub=None):
        """✦ 金标题 + 副题 + 点阵线 + 四角像素括号；返回 (卡片, 内容区, 标题 Label)。"""
        panel, line, gold = self._c("panel"), self._c("line"), self._c("gold")
        card = tk.Frame(parent, bg=panel, highlightthickness=1, highlightbackground=line)
        head = tk.Frame(card, bg=panel)
        head.pack(fill="x", padx=10, pady=(7, 0))
        tk.Label(head, text="✦", bg=panel, fg=PX_SPARK,
                 font=(self._font, 10, "bold")).pack(side="left")
        title_label = tk.Label(head, text=title, bg=panel, fg=gold,
                               font=(self._font_t, 10, "bold"))
        title_label.pack(side="left", padx=(6, 0))
        if sub:
            tk.Label(head, text="  " + sub, bg=panel, fg=self._c("muted"),
                     font=(self._font, 8)).pack(side="left", padx=(4, 0))
        _dotted_line(card, bg=panel).pack(fill="x", padx=10, pady=(5, 0))
        body = tk.Frame(card, bg=panel)
        body.pack(fill="both", expand=True, padx=10, pady=(7, 8))
        pixel_corners(card, bg=panel)
        return card, body, title_label

    def _build_ui(self):
        bg, panel, panel2, panel3 = (self._c(k) for k in ("bg", "panel", "panel2", "panel3"))
        line, gold, muted, dim, text = (self._c(k) for k in ("line", "gold", "muted", "dim", "text"))
        outer = tk.Frame(self.top, bg=bg)
        outer.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        # ---------------- 标题行：像素小艾琳 + ✦ 地图 + 副题 + 关闭 + 点阵线
        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x")
        self._head_icon = None
        try:
            icon_path = Path(__file__).resolve().parent.parent / "素材" / "头像" / "小牌_地图.png"
            if icon_path.is_file():
                self._head_icon = tk.PhotoImage(file=str(icon_path))
                tk.Label(head, image=self._head_icon, bg=bg, bd=0).pack(
                    side="left", padx=(0, 9), pady=(5, 0))
        except tk.TclError:
            self._head_icon = None
        tk.Label(head, text="✦ 艾琳的世界地图", bg=bg, fg=gold,
                 font=(self._font_t, 15, "bold")).pack(side="left")
        tk.Label(head, text="彩色实景底图 · 1 格 = 1 个世界坐标；地标与主路行程都是一次只读快照",
                 bg=bg, fg=muted, font=(self._font, 9)).pack(side="left", padx=(14, 0), pady=(7, 0))
        _btn(head, "关闭", self.close).pack(side="right")
        _dotted_line(head, bg=bg).pack(side="bottom", fill="x", pady=(8, 6))

        # 图例：颜色和形状同时给出，避免只能靠颜色辨认；主线实心、支线空心分开画。
        legend = tk.Frame(outer, bg=bg)
        legend.pack(fill="x", pady=(0, 0))
        legend_items = [
            ("●", self._c("green"), "主角"),
            ("✦", gold, "艾琳（伴随主角）"),
            ("●", KIND_STYLE["town"][0], "城镇"),
            ("★", KIND_STYLE["home"][0], "家"),
            ("◆", KIND_STYLE["main"][0], "主线地城（实心）"),
            ("○", KIND_STYLE["side"][0], "支线地城（空心）"),
            ("▲", KIND_STYLE["random"][0], "随机地城"),
        ]
        for mark, color, label in legend_items:
            tk.Label(legend, text=mark, bg=bg, fg=color,
                     font=(self._font, 11, "bold")).pack(side="left", padx=(0, 2))
            tk.Label(legend, text=label, bg=bg, fg=muted,
                     font=(self._font, 8)).pack(side="left", padx=(0, 11))
        tk.Label(legend, text="路线：只高亮主路格子，不画连续道路线", bg=bg,
                 fg=self._c("teal"), font=(self._font, 8)).pack(side="right")

        body = tk.Frame(outer, bg=bg)
        body.pack(fill="both", expand=True, pady=(8, 0))
        side = tk.Frame(body, bg=bg, width=318)
        side.pack(side="right", fill="y", padx=(11, 0))
        side.pack_propagate(False)
        left = tk.Frame(body, bg=bg)
        left.pack(side="left", fill="both", expand=True)

        # 大陆页签与控制按钮：统一换成像素小牌，选中的大陆是实心金底。
        tabs = tk.Frame(left, bg=bg)
        tabs.pack(fill="x", pady=(0, 6))
        self._region_buttons = {}
        for rid in REGION_ORDER:
            reg = world_map.get_region(int(rid)) or {}
            b = _btn(tabs, str(reg.get("name") or rid), lambda r=rid: self.set_region(r))
            b.pack(side="left", padx=(0, 5))
            self._region_buttons[rid] = b
        self._zoom_label = tk.Label(tabs, text="", bg=bg, fg=dim, font=(self._font, 8))
        self._zoom_label.pack(side="right", padx=(0, 5))
        _btn(tabs, "－", lambda: self._zoom(0.88)).pack(side="right", padx=(4, 0))
        _btn(tabs, "＋", lambda: self._zoom(1.14)).pack(side="right", padx=(4, 0))
        _btn(tabs, "重置视图", self.reset_view, fg=self._c("teal")).pack(side="right", padx=(4, 0))
        _btn(tabs, "看主角", self._focus_player, fg=self._c("green")).pack(side="right", padx=(4, 0))

        canvas_wrap = tk.Frame(left, bg=line, highlightthickness=1, highlightbackground=line)
        canvas_wrap.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(canvas_wrap, bg=SAFE_BG, highlightthickness=0, bd=0,
                                takefocus=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<MouseWheel>", self._on_map_wheel)
        self.canvas.bind("<ButtonPress-1>", self._on_map_press)
        self.canvas.bind("<B1-Motion>", self._on_map_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_map_release)
        self.canvas.bind("<Motion>", self._on_hover)
        self.canvas.bind("<Leave>", lambda _e: self._hide_hint())
        self.canvas.bind("<Button-4>", lambda e: self._zoom(1.14, e))
        self.canvas.bind("<Button-5>", lambda e: self._zoom(0.88, e))
        self._hint = tk.Label(left, text="拖动平移 · 滚轮以鼠标为中心缩放 · 悬停看坐标和名称 · 点击图标看行程 · Esc 关闭",
                              bg=bg, fg=dim, font=(self._font, 8), anchor="w")
        self._hint.pack(fill="x", pady=(4, 0))

        # ---------------- 右侧三张卡：当前位置 / 地标详情 / 本区地标
        card, wbody, _ = self._card(side, "当前位置")
        card.pack(fill="x", pady=(0, 7))
        self._where_var = tk.StringVar(value="尚未读到主角的实时位置。")
        tk.Label(wbody, textvariable=self._where_var, bg=panel, fg=text, justify="left",
                 anchor="w", font=(self._font, 9), wraplength=268).pack(fill="x")

        card2, dbody, self._detail_title = self._card(side, "地标详情")
        card2.pack(fill="x", pady=(0, 7))
        self._detail_body = tk.Label(dbody, text="点击地图上的图标，或从下面选一个地标。",
                                     bg=panel, fg=muted, justify="left", anchor="w",
                                     font=(self._font, 9), wraplength=268)
        self._detail_body.pack(fill="x")
        self._clear_btn = _btn(dbody, "清除选择 / 路线", self._clear_selection, fg=muted)
        self._clear_btn.pack(anchor="w", pady=(6, 0))

        card3, lbody, _ = self._card(side, "本区地标", "点名字看路线")
        card3.pack(fill="both", expand=True)

        list_wrap = tk.Frame(lbody, bg=panel)
        list_wrap.pack(fill="both", expand=True)
        self._list_canvas = tk.Canvas(list_wrap, bg=panel, highlightthickness=0,
                                      bd=0, width=248)
        self._list_scroll = DarkScroll(list_wrap, command=self._list_canvas.yview, bg=panel)
        self._list_canvas.configure(yscrollcommand=self._list_scroll.set)
        self._list_scroll.pack(side="right", fill="y", padx=(6, 0))
        self._list_canvas.pack(side="left", fill="both", expand=True)
        self._list_inner = tk.Frame(self._list_canvas, bg=panel)
        self._list_window = self._list_canvas.create_window((0, 0), window=self._list_inner,
                                                            anchor="nw")
        self._list_inner.bind("<Configure>", self._on_list_inner_configure)
        self._list_canvas.bind("<Configure>", self._on_list_canvas_configure)
        self._list_canvas.bind("<MouseWheel>", self._on_list_wheel)
        self._list_inner.bind("<MouseWheel>", self._on_list_wheel)

    def _initial_layout(self):
        if self._closed:
            return
        try:
            self.top.update_idletasks()
            self.fit_map()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ data
    def update_state(self, state):
        if self._closed:
            return
        self._state = dict(state) if isinstance(state, dict) else None
        if self._closed:
            return
        try:
            self._refresh_where()
            self._refresh_detail()
            self.redraw()
        except tk.TclError:
            pass

    def open(self, command=None, state=None):
        """从主界面的“世界地图”按钮或 AI 地图指令进入。"""
        if self._closed:
            return
        if state is not None:
            self._state = dict(state) if isinstance(state, dict) else None
        self.top.deiconify()
        self.top.lift()
        try:
            self.top.focus_set()
        except tk.TclError:
            pass
        rid_now = world_map.region_for_state(self._state)
        if command is not None:
            target_rid = str(rid_now) if str(rid_now) in REGION_ORDER else self._region
            if target_rid != self._region:
                self.set_region(target_rid)
            dest = command.get("destination") if isinstance(command, dict) else None
            site = world_map.find_site(int(self._region), dest, self._state) if dest else None
            if site is not None:
                self._select_site(site, focus=True)
            elif isinstance(command, dict) and command.get("site_id"):
                site = self._find_site_by_id(command.get("site_id"))
                if site is not None:
                    self._select_site(site, focus=True)
            else:
                self._clear_selection()
                self.fit_map()
            self._opened_once = True
            return
        if not self._opened_once:
            if str(rid_now) in REGION_ORDER and str(rid_now) != self._region:
                self.set_region(str(rid_now))
            self._opened_once = True
            self._refresh_where()
            self._refresh_detail()
            self.fit_map()
        else:
            self._refresh_where()
            self.redraw()

    def set_region(self, rid):
        rid = str(rid)
        if rid not in REGION_ORDER:
            return
        self._region = rid
        self._selected_id = None
        self._auto_fit = True
        self._refresh_region_buttons()
        self._populate_site_list()
        self._refresh_where()
        self._refresh_detail()
        self.fit_map()

    def _refresh_region_buttons(self):
        for rid, b in getattr(self, "_region_buttons", {}).items():
            active = rid == self._region
            try:
                b.set_accent(active)
            except Exception:
                pass

    def _find_site_by_id(self, sid):
        for s in self._sites:
            if s.get("id") == sid:
                return s
        return None

    def _refresh_sites(self):
        self._sites = world_map.sites_for_region(int(self._region), self._state)
        if self._selected_id is not None and self._find_site_by_id(self._selected_id) is None:
            self._selected_id = None

    def _populate_site_list(self):
        if self._closed:
            return
        for child in self._list_inner.winfo_children():
            child.destroy()
        self._site_buttons = {}
        self._list_canvas.yview_moveto(0)
        self._refresh_sites()
        groups = [
            ("家与城镇", ("home", "town")),
            ("主线 / 迷宫", ("main",)),
            ("支线 / 特色地点", ("side",)),
            ("本局随机地城", ("random",)),
        ]
        for title, kinds in groups:
            items = [s for s in self._sites if s.get("kind") in kinds]
            if not items:
                continue
            tk.Label(self._list_inner, text="▍" + title, bg=self._c("panel"),
                     fg=self._c("gold_soft"), font=(self._font, 8, "bold"),
                     anchor="w").pack(fill="x", pady=(8, 3))
            for site in items:
                kind = site.get("kind")
                color = KIND_STYLE.get(kind, (self._c("muted"), "地标"))[0]
                sid = site.get("id")
                prefix = {"home": "★ ", "main": "◆ ", "side": "○ ", "random": "▲ "}.get(kind, "● ")
                # 用深色行卡代替原生按钮：底色比面板亮一档，悬停与选中转 panel3。
                b = tk.Label(self._list_inner,
                             text=f"{prefix}{site.get('name')}  ({site.get('x')},{site.get('y')})",
                             bg=self._c("panel2"), fg=color, anchor="w", padx=8, pady=4,
                             font=(self._font, 9), cursor="hand2", justify="left")
                b.pack(fill="x", pady=1)
                b.bind("<Button-1>", lambda e, s=site: self._select_site(s, focus=True))
                b.bind("<MouseWheel>", self._on_list_wheel)
                b.bind("<Enter>", lambda e, k=sid: self._hover_site_row(k, True))
                b.bind("<Leave>", lambda e, k=sid: self._hover_site_row(k, False))
                self._site_buttons[sid] = b
        self._refresh_site_button_styles()
        self._refresh_where()
        self._refresh_detail()

    def _style_site_row(self, b, sid, hover=False):
        if not b.winfo_exists():
            return
        s = self._find_site_by_id(sid)
        kind = s.get("kind") if s else ""
        color = KIND_STYLE.get(kind, (self._c("muted"), ""))[0]
        if sid == self._selected_id:
            b.configure(bg=self._c("panel3"), fg=self._c("gold"))
        elif hover:
            b.configure(bg=self._c("panel3"), fg=color)
        else:
            b.configure(bg=self._c("panel2"), fg=color)

    def _hover_site_row(self, sid, on):
        b = self._site_buttons.get(sid)
        if b is not None:
            self._style_site_row(b, sid, hover=on)

    def _refresh_site_button_styles(self):
        for sid, b in self._site_buttons.items():
            self._style_site_row(b, sid)

    def _on_list_inner_configure(self, _event=None):
        if self._closed:
            return
        try:
            self._list_canvas.configure(scrollregion=self._list_canvas.bbox("all"))
        except tk.TclError:
            pass

    def _on_list_canvas_configure(self, event):
        if self._closed:
            return
        try:
            self._list_canvas.itemconfigure(self._list_window, width=event.width)
        except tk.TclError:
            pass

    def _on_list_wheel(self, event):
        if self._closed:
            return "break"
        d = getattr(event, "delta", 0)
        if d:
            self._list_canvas.yview_scroll(int(-d / 120.0) or (-1 if d > 0 else 1), "units")
        elif getattr(event, "num", None) == 4:
            self._list_canvas.yview_scroll(-1, "units")
        elif getattr(event, "num", None) == 5:
            self._list_canvas.yview_scroll(1, "units")
        return "break"

    # --------------------------------------------------------------- selection
    def _select_site(self, site, focus=False):
        if not isinstance(site, dict) or site.get("id") not in self._site_buttons:
            if not isinstance(site, dict):
                return
            # 外部 command 可能只带名称：按当前大陆再查一次。
            found = world_map.find_site(int(self._region), site.get("name"), self._state)
            if found is None:
                return
            site = found
        self._selected_id = site.get("id")
        self._refresh_site_button_styles()
        self._refresh_detail()
        self.redraw()
        if focus:
            self._focus_selection(site)

    def _focus_selection(self, site):
        """选中地标后的视角：有主路就对准目标；无主路按需求居中到主角。"""
        player = self._player_here()
        plan = world_map.plan_route(self._state, site) if player is not None else None
        if plan is not None and not plan.get("ok") and player is not None:
            self._focus_world(player[0], player[1],
                              min_scale=max(self._fit_scale() * 1.25, 0.55))
            self._set_hint("无主路连接：视角已居中到主角，只高亮主角和目标，不估路线和天数。",
                           self._c("rose"))
            return
        self._focus_world(site.get("x"), site.get("y"),
                          min_scale=max(self._fit_scale() * 1.35, 0.5))

    def _set_hint(self, text, color=None):
        try:
            self._hint.configure(text=text, fg=color or self._c("dim"))
        except tk.TclError:
            pass

    def _clear_selection(self):
        self._selected_id = None
        self._refresh_site_button_styles()
        self._refresh_detail()
        self.redraw()

    def _selected_site(self):
        return self._find_site_by_id(self._selected_id) if self._selected_id is not None else None

    def _player_here(self):
        if not isinstance(self._state, dict):
            return None
        try:
            actual_rid = world_map.region_for_state(self._state)
            if actual_rid is None or int(actual_rid) != int(self._region):
                return None
        except (TypeError, ValueError):
            return None
        return world_map.player_position(self._state)

    def _refresh_where(self):
        if self._closed:
            return
        reg = world_map.get_region(int(self._region)) or {}
        p = self._player_here()
        if p is not None:
            area = world_map.current_place_name(self._state)
            speed = world_map.player_speed(self._state)
            text = f"主角：{area} · 世界格 ({p[0]}, {p[1]}) · 速度 {speed}\n大陆：{reg.get('name', '')}　艾琳：伴随在主角身边"
        else:
            text = f"主角现在不在这张大陆（{reg.get('name', '未知')}），其他大陆不能从这里估算主路行程。"
        try:
            self._where_var.set(text)
        except tk.TclError:
            pass

    def _via_names(self, plan):
        path = plan.get("path") or []
        if len(path) <= 2:
            return []
        inner = {tuple(p) for p in path[2:-1]}
        out = []
        for s in self._sites:
            if s.get("id") == self._selected_id:
                continue
            try:
                if (int(s.get("x")), int(s.get("y"))) in inner:
                    out.append(str(s.get("name")))
            except (TypeError, ValueError):
                continue
        return out

    def _refresh_detail(self):
        if self._closed or not hasattr(self, "_detail_body"):
            return
        site = self._selected_site()
        if site is None:
            try:
                self._detail_title.configure(text="地标详情", fg=self._c("gold"))
                self._detail_body.configure(
                    text="点击地图上的图标，或从下面选一个地标。\n我会在这里给出它的位置，以及能否沿主路到达、大约要走几天。",
                    fg=self._c("muted"))
            except tk.TclError:
                pass
            return
        kind = str(site.get("kind") or "side")
        color, kind_name = KIND_STYLE.get(kind, (self._c("gold"), "地标"))
        try:
            self._detail_title.configure(text=str(site.get("name") or "地标"), fg=color)
        except tk.TclError:
            return
        lines = [f"{kind_name} · 地图格 ({site.get('x')}, {site.get('y')})"]
        try:
            min_lv = int(site.get("min_level") or 0)
            max_lv = int(site.get("max_level") or 0)
        except (TypeError, ValueError):
            min_lv = max_lv = 0
        if min_lv > 0 or max_lv > 0:
            if max_lv > min_lv:
                lines.append(f"建议等级 Lv {min_lv}–{max_lv}")
            else:
                lines.append(f"建议等级 Lv {min_lv or max_lv}")
        lines.append("")
        if self._player_here() is None:
            lines.append("主角不在这张大陆，无法从这里给出主路路线或天数。可以看地标位置和介绍。")
        else:
            plan = world_map.plan_route(self._state, site)
            if plan.get("ok"):
                lines.append(f"主路行程：{plan.get('days_text')}（约 {plan.get('steps')} 格）")
                bearing = plan.get("bearing_text") or world_map.bearing_text(plan.get("path") or [])
                if bearing:
                    lines.append(f"方向摘要：{bearing}")
                seq = ["主角"] + self._via_names(plan) + [str(site.get("name") or "目标")]
                lines.append("路径节点序列：" + " → ".join(seq))
                lines.append(f"估算依据：实际速度 {plan.get('speed')}；一天约走 "
                             f"{round(float(plan.get('tiles_per_day') or 0), 1)} 格；"
                             f"主角到主路的接近距离 {plan.get('start_approach')} 格。")
                lines.append("高亮格子是四向最短路粗估，不含绕路、天气、休息或游戏演出，不是精确承诺。")
            else:
                lines.append("主路：无主路连接")
                lines.append(str(plan.get("message") or "这里没有与主路网连通。"))
                lines.append("已把视角居中到主角，并同时高亮主角与这个目标；不给路线和天数。")
        lines.append("（没有主路接通时，地图只标位置，不画路线、不给天数。）")
        try:
            self._detail_body.configure(text="\n".join(lines), fg=self._c("text"))
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- geometry
    def _region_size(self):
        reg = world_map.get_region(int(self._region)) or {}
        try:
            return int(reg["width"]), int(reg["height"])
        except (KeyError, TypeError, ValueError):
            return 95, 55

    def _canvas_size(self):
        try:
            return max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        except tk.TclError:
            return 1, 1

    def _fit_scale(self):
        w, h = self._region_size()
        cw, ch = self._canvas_size()
        return max(0.16, min((cw - 4) / float(w), (ch - 4) / float(h)))

    def fit_map(self):
        if self._closed:
            return
        try:
            cw, ch = self._canvas_size()
            if cw <= 4 or ch <= 4:
                self.top.after(120, self.fit_map)
                return
            self._scale = self._fit_scale()
            self._auto_fit = True
            self.redraw()
            self.canvas.xview_moveto(0)
            self.canvas.yview_moveto(0)
        except tk.TclError:
            pass

    def _on_canvas_configure(self, _event=None):
        if self._closed:
            return
        if self._fit_job is not None:
            try:
                self.top.after_cancel(self._fit_job)
            except Exception:
                pass
        self._fit_job = self.top.after(100, self._after_configure)

    def _after_configure(self):
        self._fit_job = None
        if self._closed:
            return
        try:
            if self._auto_fit:
                self.fit_map()
            else:
                self.redraw()
        except tk.TclError:
            pass

    def _focus_world(self, x, y, min_scale=None):
        """把某个世界格放到视口中间；用于列表/AI 指令/看主角。"""
        if self._closed or x is None or y is None:
            return
        try:
            x = float(x) + 0.5
            y = float(y) + 0.5
            if min_scale is not None and self._scale < min_scale:
                self._scale = min(self._max_scale(), max(self._scale, float(min_scale)))
                self._auto_fit = False
                self.redraw()
            ww = self._region_size()[0] * self._scale
            hh = self._region_size()[1] * self._scale
            cw, ch = self._canvas_size()
            self.top.update_idletasks()
            vx = float(self.canvas.canvasy(0))
            self.canvas.xview_moveto(max(0.0, min(1.0, (x * self._scale - cw / 2) / max(1.0, ww))))
            self.canvas.yview_moveto(max(0.0, min(1.0, (y * self._scale - ch / 2) / max(1.0, hh))))
        except (tk.TclError, TypeError, ValueError):
            pass

    def _focus_player(self):
        p = self._player_here()
        if p is None:
            try:
                self._hint.configure(text="主角现在不在这张大陆；先切到主角当前所在的大陆。", fg=self._c("gold_soft"))
            except tk.TclError:
                pass
            return
        self._focus_world(p[0], p[1], min_scale=max(self._fit_scale(), 0.62))
        try:
            self._hint.configure(text="已把主角的位置放到地图中央。", fg=self._c("dim"))
        except tk.TclError:
            pass

    def _max_scale(self):
        # 缩放上限来自 数据\世界地图.json 的 display.zoom_max_ratio（相对适应窗口）；
        # 适应窗口本身的倍率随窗口大小变化，所以下限也必须跟着变。
        try:
            ratio = float(self._display.get("zoom_max_ratio", 4.0))
        except (TypeError, ValueError):
            ratio = 4.0
        return max(self._fit_scale(), self._fit_scale() * max(1.0, ratio))

    def _min_scale(self):
        try:
            ratio = float(self._display.get("zoom_min_ratio", 0.5))
        except (TypeError, ValueError):
            ratio = 0.5
        return max(0.1, self._fit_scale() * max(0.1, min(1.0, ratio)))

    def _zoom_text(self):
        fit = max(1e-6, self._fit_scale())
        return f"{self._scale / fit:.2f}× 适应窗口 · 滚轮以鼠标为中心缩放"

    def _zoom(self, factor, event=None):
        if self._closed:
            return
        try:
            old = float(self._scale)
            new = max(self._min_scale(), min(self._max_scale(), old * float(factor)))
            if abs(new - old) < 1e-5:
                return
            cw, ch = self._canvas_size()
            if event is not None:
                ex, ey = event.x, event.y
                ax = self.canvas.canvasx(ex)
                ay = self.canvas.canvasy(ey)
            else:
                ex, ey = cw / 2.0, ch / 2.0
                ax = self.canvas.canvasx(ex)
                ay = self.canvas.canvasy(ey)
            wx, wy = ax / old, ay / old
            self._scale = new
            self._auto_fit = False
            self.redraw()
            self.top.update_idletasks()
            ww = self._region_size()[0] * new
            hh = self._region_size()[1] * new
            self.canvas.xview_moveto(max(0.0, min(1.0, (wx * new - ex) / max(1.0, ww))))
            self.canvas.yview_moveto(max(0.0, min(1.0, (wy * new - ey) / max(1.0, hh))))
        except (tk.TclError, ValueError, ZeroDivisionError):
            pass

    def _on_hover(self, event):
        """悬停显示“格子坐标 + 节点名”；没有节点时只给坐标。"""
        if self._closed or not self._display.get("hover_hint", True):
            return
        try:
            tx = self.canvas.canvasx(event.x) / max(1e-6, self._scale)
            ty = self.canvas.canvasy(event.y) / max(1e-6, self._scale)
        except (tk.TclError, ZeroDivisionError):
            return
        w, h = self._region_size()
        if not (0 <= tx < w and 0 <= ty < h):
            self._hide_hint()
            return
        best, best_d = None, 1.15
        for s in self._sites:
            try:
                d = ((float(s["x"]) + 0.5 - tx) ** 2 + (float(s["y"]) + 0.5 - ty) ** 2) ** 0.5
            except (KeyError, TypeError, ValueError):
                continue
            if d < best_d:
                best, best_d = s, d
        if best is not None:
            color, kind_name = KIND_STYLE.get(str(best.get("kind") or "side"),
                                              (self._c("muted"), "地标"))
            text = (f"{best.get('name')} · {kind_name}\n"
                    f"格 ({best.get('x')}, {best.get('y')})")
            self._show_hint(event.x_root + 16, event.y_root + 18, text, color)
        else:
            self._show_hint(event.x_root + 16, event.y_root + 18,
                            f"格 ({int(tx)}, {int(ty)})", self._c("muted"))

    def _show_hint(self, x, y, text, color=None):
        try:
            if self._hint_win is None or not self._hint_win.winfo_exists():
                win = tk.Toplevel(self.top)
                win.overrideredirect(True)
                win.configure(bg="#385655")
                self._hint_label = tk.Label(win, text=text, bg=HOVER_BG, fg=color or PALE,
                                            justify="left", padx=8, pady=4,
                                            font=(self._font, 9))
                self._hint_label.pack(padx=1, pady=1)
                self._hint_win = win
                self._hint_text = ""
            if text != self._hint_text:
                self._hint_label.configure(text=text, fg=color or PALE)
                self._hint_text = text
            self._hint_win.geometry(f"+{int(x)}+{int(y)}")
            self._hint_win.deiconify()
            self._hint_win.lift()
        except tk.TclError:
            self._hint_win = None

    def _hide_hint(self):
        try:
            if self._hint_win is not None and self._hint_win.winfo_exists():
                self._hint_win.withdraw()
        except tk.TclError:
            pass

    def reset_view(self):
        """重置视图：回到适应窗口，并清掉选中与高亮。"""
        self._selected_id = None
        self._refresh_site_button_styles()
        self._refresh_detail()
        self.fit_map()
        self._set_hint("视图已重置：整张大陆铺满窗口，选中和路径高亮都已清空。", self._c("teal"))

    def _on_map_wheel(self, event):
        d = getattr(event, "delta", 0)
        if d > 0:
            self._zoom(1.14, event)
        elif d < 0:
            self._zoom(0.88, event)
        return "break"

    def _on_map_press(self, event):
        self._drag_moved = False
        try:
            self._drag_start = (event.x, event.y, self.canvas.canvasx(0), self.canvas.canvasy(0))
            self._drag_origin_fraction = (self.canvas.xview()[0], self.canvas.yview()[0])
        except tk.TclError:
            self._drag_start = None

    def _on_map_motion(self, event):
        if self._drag_start is None:
            return
        sx, sy, ox, oy = self._drag_start
        dx, dy = event.x - sx, event.y - sy
        if abs(dx) + abs(dy) < 4:
            return
        self._drag_moved = True
        try:
            ww = max(1.0, self._region_size()[0] * self._scale)
            hh = max(1.0, self._region_size()[1] * self._scale)
            self.canvas.xview_moveto(max(0.0, min(1.0, (ox - dx) / ww)))
            self.canvas.yview_moveto(max(0.0, min(1.0, (oy - dy) / hh)))
        except tk.TclError:
            pass

    def _on_map_release(self, event):
        moved = self._drag_moved
        self._drag_start = None
        self._drag_moved = False
        if moved or self._closed:
            return
        try:
            cx = self.canvas.canvasx(event.x)
            cy = self.canvas.canvasy(event.y)
            tx, ty = cx / self._scale, cy / self._scale
            best, best_d = None, 1.1
            for s in self._sites:
                try:
                    d = ((float(s["x"]) + 0.5 - tx) ** 2 + (float(s["y"]) + 0.5 - ty) ** 2) ** 0.5
                except (KeyError, TypeError, ValueError):
                    continue
                # 屋子/主线标记稍大，点击也宽容一点。
                tol = best_d if s.get("kind") not in ("home", "main") else max(best_d, 1.45)
                if d < tol:
                    best, best_d = s, d
            if best is not None:
                self._select_site(best)
        except (tk.TclError, ValueError, ZeroDivisionError):
            pass

    # ---------------------------------------------------------------- drawing
    def _load_pil(self, rid):
        if rid in self._pil_cache:
            return self._pil_cache[rid]
        reg = world_map.get_region(int(rid)) or {}
        path = Path(world_map.ASSET_DIR) / str(reg.get("image") or "")
        try:
            img = Image.open(str(path)).convert("RGB")
        except Exception:
            img = Image.new("RGB", (world_map.get_region(int(rid))["width"] * 32,
                                     world_map.get_region(int(rid))["height"] * 32), "#294d32")
            ImageDraw = None
        self._pil_cache[rid] = img
        return img

    def _map_photo_for(self, rid, scale):
        # 同一轮只缓存当前图，避免缩放时把几十 MB 的位图都留在内存里。
        src = self._load_pil(rid)
        reg = world_map.get_region(int(rid)) or {}
        tile_px = max(1, int(reg.get("tile_px") or 32))
        # _scale 的单位是「屏幕像素 / 世界格」，不是源图倍率。
        factor = float(scale) / float(tile_px)
        ww = max(2, int(round(src.width * factor)))
        hh = max(2, int(round(src.height * factor)))
        key = (rid, ww, hh)
        if self._map_photo is not None and self._map_photo_key == key:
            return self._map_photo, ww, hh
        img = src.resize((ww, hh), Image.Resampling.LANCZOS)
        self._map_photo = ImageTk.PhotoImage(img)
        self._map_photo_key = key
        return self._map_photo, ww, hh

    def redraw(self):
        if self._closed or self._render_pending:
            return
        self._render_pending = True
        try:
            self._do_redraw()
        except tk.TclError:
            pass
        finally:
            self._render_pending = False

    def _do_redraw(self):
        if self._closed:
            return
        c = self.canvas
        try:
            c.delete("all")
            self._occupied = []
            cw, ch = self._canvas_size()
            if cw <= 4 or ch <= 4:
                return
            rid = int(self._region)
            reg = world_map.get_region(rid) or {}
            src_w, src_h = self._region_size()
            scale = float(self._scale)
            photo, ww, hh = self._map_photo_for(str(rid), scale)
            c.configure(scrollregion=(0, 0, ww, hh), bg=SAFE_BG)
            c.create_image(0, 0, image=photo, anchor="nw", tags=("basemap",))
            # redraw 前 _refresh_sites 可能由状态更新改变（随机地城）。
            self._sites = world_map.sites_for_region(rid, self._state)
            selected = self._selected_site()
            # 规划结果只高亮格子与节点，不画连续道路线（需求 1.1 / 1.3）。
            self._route_plan = None
            if selected is not None and self._player_here() is not None:
                plan = world_map.plan_route(self._state, selected)
                if plan.get("ok"):
                    self._route_plan = plan
                    cells = world_map.route_cells(plan)
                    for cell in cells[1:-1]:
                        x0, y0 = cell[0] * scale, cell[1] * scale
                        c.create_rectangle(x0, y0, x0 + scale, y0 + scale, fill="#4de4fb",
                                           outline="", stipple="gray50", tags=("route_cell",))
                    on_path = set(cells)
                    for s in self._sites:
                        try:
                            cell = (int(s["x"]), int(s["y"]))
                        except (KeyError, TypeError, ValueError):
                            continue
                        if cell in on_path and s.get("id") != selected.get("id"):
                            rx, ry = (cell[0] + 0.5) * scale, (cell[1] + 0.5) * scale
                            c.create_oval(rx - 7, ry - 7, rx + 7, ry + 7, outline="#7fe9ff",
                                          width=1, tags=("route_node",))
                # 目的地的光圈（有路金色实线，无路玫红虚线：只标位置，不给路线）
                try:
                    tx = (float(selected["x"]) + 0.5) * scale
                    ty = (float(selected["y"]) + 0.5) * scale
                    if plan.get("ok"):
                        c.create_oval(tx - 15, ty - 15, tx + 15, ty + 15,
                                      outline=self._c("gold"), width=2,
                                      tags=("destination_ring",))
                    else:
                        c.create_oval(tx - 17, ty - 17, tx + 17, ty + 17,
                                      outline=self._c("rose"), width=2, dash=(4, 3),
                                      tags=("destination_ring",))
                except (KeyError, TypeError, ValueError):
                    pass
            # 玩家和艾琳只留图标，不再在地图上叠写名字牌。
            player = self._player_here()
            px = py = ax = ay = None
            if player is not None:
                px = (float(player[0]) + 0.5) * scale
                py = (float(player[1]) + 0.5) * scale
                ax, ay = px + 21, py + 16
                # 艾琳始终伴随主角显示；这是军师的位置，不是游戏内存里的独立 NPC 坐标。
            self._draw_sites(scale, selected)
            if player is not None:
                self._draw_player_and_ailin(px, py, ax, ay, [])
            if selected is not None and player is not None and self._route_plan is None:
                # 无主路：主角也套一圈虚线，和目标的玫红虚线圈成对。
                c.create_oval(px - 20, py - 20, px + 20, py + 20, outline=self._c("rose"),
                              width=2, dash=(4, 3), tags=("player_ring",))
            self._draw_scale_note(ww, hh)
            self._zoom_label.configure(text=self._zoom_text())
        except tk.TclError:
            pass

    def _draw_sites(self, scale, selected):
        c = self.canvas
        order = {"home": 0, "town": 1, "main": 2, "side": 3, "random": 4}
        sites = sorted(self._sites, key=lambda s: (order.get(s.get("kind"), 9), str(s.get("name"))))
        # 地图上只画点位图标，不再叠写地点名称，避免几十个标签把底图和路线盖住。
        # 地名看右侧清单；颜色和形状的含义看顶部图例。
        for s in sites:
            try:
                x = (float(s["x"]) + 0.5) * scale
                y = (float(s["y"]) + 0.5) * scale
            except (KeyError, TypeError, ValueError):
                continue
            kind = str(s.get("kind") or "side")
            color = KIND_STYLE.get(kind, (self._c("muted"), ""))[0]
            is_sel = selected is not None and s.get("id") == selected.get("id")
            self._draw_marker(x, y, kind, color, is_sel, scale)

    def _draw_marker(self, x, y, kind, color, selected, scale):
        c = self.canvas
        if selected:
            r = 14 if kind in ("home", "main") else 12
            c.create_oval(x - r - 3, y - r - 3, x + r + 3, y + r + 3,
                          outline=self._c("gold"), width=2, tags=("selection_ring",))
        if kind == "home":
            self._star(x, y, 10, color, outline="#fff2b8")
        elif kind == "main":
            r = 8
            c.create_polygon(x, y - r, x + r, y, x, y + r, x - r, y, fill=color,
                             outline="#fff0ed", width=1, tags=("site_marker",))
        elif kind == "random":
            # 随机地城：紫色实心三角。
            r = 6
            c.create_polygon(x, y - r, x + r, y + r * 0.8, x - r, y + r * 0.8,
                             fill=color, outline="#f1e9ff", width=1, tags=("site_marker",))
        elif kind == "side":
            # 支线地城：橙红空心圈，和主线红实心菱形分开认。
            r = 6.2
            c.create_oval(x - r, y - r, x + r, y + r, fill="", outline=color,
                          width=2.2, tags=("site_marker",))
        else:  # 城镇
            r = 7
            c.create_oval(x - r, y - r, x + r, y + r, fill=color,
                          outline="#f3fbff", width=1.5, tags=("site_marker",))
            c.create_oval(x - 2.3, y - 2.3, x + 2.3, y + 2.3, fill="#0d2438",
                          outline="", tags=("site_marker",))

    def _star(self, x, y, r, fill, outline="#ffffff", n=5):
        import math
        pts = []
        for i in range(n * 2):
            ang = -math.pi / 2 + i * math.pi / n
            rr = r if i % 2 == 0 else r * 0.44
            pts.extend((x + rr * math.cos(ang), y + rr * math.sin(ang)))
        self.canvas.create_polygon(*pts, fill=fill, outline=outline, width=1.2, tags=("site_marker",))

    def _label_rect(self, x, y, text, family, size, bold=False):
        f = tkfont.Font(root=self.top, family=family, size=size,
                        weight="bold" if bold else "normal")
        w = f.measure(text) + 14
        h = f.metrics("linespace") + 6
        return (int(x), int(y), int(x + w), int(y + h), text, family, size, bold)

    @staticmethod
    def _overlap(a, b, gap=2):
        return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or
                    a[3] + gap <= b[1] or b[3] + gap <= a[1])

    def _draw_label(self, box, fg, outline):
        x, y, _x2, _y2, text, family, size, bold = box
        c = self.canvas
        c.create_rectangle(x, y, x + self._text_w(box) + 14, y + self._text_h(box) + 6,
                           fill="#101c1e", outline=outline, width=1, tags=("label_box",))
        c.create_text(x + 7, y + 3, text=text, fill=fg, anchor="nw",
                      font=(family, size, "bold" if bold else "normal"), tags=("label_text",))

    def _text_w(self, box):
        _, _, _, _, text, family, size, bold = box
        f = tkfont.Font(root=self.top, family=family, size=size,
                        weight="bold" if bold else "normal")
        return f.measure(text)

    def _text_h(self, box):
        _, _, _, _, _text, family, size, bold = box
        f = tkfont.Font(root=self.top, family=family, size=size,
                        weight="bold" if bold else "normal")
        return f.metrics("linespace")

    def _place_site_label(self, x, y, text, color, selected, force=False):
        ww = self._region_size()[0] * self._scale
        hh = self._region_size()[1] * self._scale
        f = tkfont.Font(root=self.top, family=self._font, size=8, weight="bold")
        w = f.measure(text) + 14
        h = f.metrics("linespace") + 6
        candidates = [
            (x + 11, y - h / 2), (x - w - 11, y - h / 2),
            (x - w / 2, y - h - 11), (x - w / 2, y + 11),
            (x + 9, y - h - 5), (x - w - 9, y + 5),
            (x + 9, y + 5), (x - w - 9, y - h - 5),
        ]
        chosen = None
        for cx, cy in candidates:
            cx = max(2, min(ww - w - 2, cx))
            cy = max(2, min(hh - h - 2, cy))
            box = (int(cx), int(cy), int(cx + w), int(cy + h), text, self._font, 8, True)
            if not any(self._overlap(box, b, 2) for b in self._occupied):
                chosen = box
                break
            if chosen is None:
                chosen = box
        if chosen is None:
            return False
        if not force:
            # 贴边时可能兜底到碰撞位置；能避让的候选已经在上面选中。
            pass
        if force or not any(self._overlap(chosen, b, 2) for b in self._occupied):
            self._occupied.append(chosen)
            self._draw_label(chosen, fg=self._c("gold") if selected else color,
                             outline=self._c("gold") if selected else color)
            return True
        # 普通支线标签在太拥挤时宁可不画字，图标仍保留，右侧清单仍可点。
        return False

    def _draw_player_and_ailin(self, px, py, ax, ay, boxes):
        c = self.canvas
        # 艾琳：金色圆章里一个“艾”，明确是军师伴随位置。
        c.create_oval(ax - 9, ay - 9, ax + 9, ay + 9, fill=self._c("gold"),
                      outline="#fff1c5", width=1.5, tags=("ailin_marker",))
        c.create_text(ax, ay, text="艾", fill="#35240d", font=(self._font_t, 7, "bold"),
                      tags=("ailin_marker",))
        # 主角：绿色发光环 + 白色方向箭头。
        c.create_oval(px - 13, py - 13, px + 13, py + 13, outline="#235b34", width=3,
                      tags=("player_glow",))
        c.create_oval(px - 9, py - 9, px + 9, py + 9, fill="#14512c",
                      outline=self._c("green"), width=2, tags=("player_marker",))
        c.create_polygon(px, py - 5, px + 5, py + 4, px, py + 1.5, px - 5, py + 4,
                         fill=PALE, outline="", tags=("player_marker",))
        # 连线只是视觉上表示艾琳在主角身边，不是寻路线。
        c.create_line(px + 8, py + 7, ax - 7, ay - 6, fill="#8b764b", width=1,
                      dash=(2, 2), tags=("ailin_link",))
        # 名字已统一由图例/右侧清单承担；这里保留图标、光圈和连线即可。

    def _draw_fixed_label(self, box, fg, outline):
        x, y, _x2, _y2, text, family, size, bold = box
        c = self.canvas
        w = self._text_w(box) + 14
        h = self._text_h(box) + 6
        c.create_rectangle(x, y, x + w, y + h, fill="#0b1719", outline=outline,
                           width=1.2, tags=("player_label",))
        c.create_text(x + 7, y + 3, text=text, fill=fg, anchor="nw",
                      font=(family, size, "bold" if bold else "normal"), tags=("player_label",))

    def _draw_scale_note(self, ww, hh):
        # 在整张地图左上压一枚小铭牌；不影响点击。
        c = self.canvas
        reg = world_map.get_region(int(self._region)) or {}
        txt = f"{reg.get('name', '')} · {self._region_size()[0]}×{self._region_size()[1]} 格"
        c.create_rectangle(8, 8, 8 + 12 * len(txt) + 20, 31, fill="#0b1719", outline="#385655",
                           width=1, tags=("map_plate",))
        c.create_text(18, 19, text=txt, fill=PALE, font=(self._font, 8, "bold"), anchor="w",
                      tags=("map_plate",))

    # ------------------------------------------------------------------- close
    def hide(self):
        """收起地图窗口（不销毁，再点「地图」小牌直接展开）。"""
        self._hide_hint()
        try:
            self.top.withdraw()
        except tk.TclError:
            pass

    def is_visible(self):
        if self._closed:
            return False
        try:
            return bool(self.top.winfo_exists()) and bool(self.top.winfo_ismapped())
        except tk.TclError:
            return False

    def close(self):
        self._hide_hint()
        try:
            if self._hint_win is not None and self._hint_win.winfo_exists():
                self._hint_win.destroy()
        except tk.TclError:
            pass
        self._hint_win = None
        self._closed = True
        try:
            if self._fit_job is not None:
                self.top.after_cancel(self._fit_job)
        except Exception:
            pass
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    def winfo_exists(self):
        if self._closed:
            return False
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False


MapWindow = WorldMapWindow

__all__ = ["WorldMapWindow", "MapWindow", "KIND_STYLE", "REGION_ORDER"]
