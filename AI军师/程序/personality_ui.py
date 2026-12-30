# -*- coding: utf-8 -*-
"""艾琳的性格表：六维雷达图，数据来自当前存档的记忆。

视觉层与军师主界面、记忆簿同一套：墨绿石墨底 + 灯笼暖金 + 像素小牌/点阵线/四角括号。
控件直接从 memory_ui 取用（那套自绘件的唯一出处），避免两份画法各自走样。
"""
from __future__ import annotations

import font_setup

import math
import tkinter as tk
from pathlib import Path

import memory_store
import personality
from memory_ui import (_btn, _dotted_line, pix_entry, pixel_corners,
                       PX_DIM, PX_GOLD, PX_SPARK)

# 与 elona_advisor.pyw / memory_ui.py 完全一致的军师配色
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
BLUE = "#84c3dc"
ROSE = "#ef8f9c"
GRID = "#22302d"        # 雷达网格：比背景亮一档的墨绿
FILL_HI = "#1f4a44"     # 有明显倾向时的多边形填充
FILL_LO = "#1c2a28"     # 接近中性时的填充
FONT = "Microsoft YaHei UI"      # 正文：主程序启动时改成思源黑体
FONT_T = "Microsoft YaHei UI"    # 标题/展示：改成鸿蒙黑体


def _pix_text(parent, height=3, wrap="word"):
    """1px 描边的深色多行输入框，和记忆簿里的单行输入统一面孔。"""
    box = tk.Frame(parent, bg=LINE, padx=1, pady=1)
    txt = tk.Text(box, height=height, bg=PANEL2, fg=TEXT, insertbackground=GOLD,
                  relief="flat", bd=0, highlightthickness=0, wrap=wrap,
                  font=(FONT, 9), padx=8, pady=5)
    txt.pack(fill="both", expand=True)
    return box, txt


class PersonalityDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.pstore = app.personality_store
        self.title("艾琳的性格表 · 由记忆累积")
        self.configure(bg=BG)
        self.geometry(font_setup.geom(self, 1000, 900))
        self.minsize(960, 800)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.rows = {}
        self._build()
        self.refresh()

    def _on_close(self):
        try:
            self.app._personality_win = None
        except Exception:
            pass
        self.destroy()

    # ------------------------------------------------------------------ 卡片
    def _card(self, parent, title, sub=None, button=None, pad=12):
        """✦ 金标题 + 副题 + 可选右上小牌 + 点阵线 + 四角像素括号。"""
        card = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        head = tk.Frame(card, bg=PANEL)
        head.pack(fill="x", padx=pad, pady=(8, 0))
        tk.Label(head, text="✦", bg=PANEL, fg=PX_SPARK,
                 font=(FONT, 10, "bold")).pack(side="left")
        tk.Label(head, text=title, bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left", padx=(6, 0))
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
        return card, body, btn

    # ------------------------------------------------------------------ 布局
    def _build(self):
        # ---------- 标题行：像素小艾琳 + ✦ 书名 + 副题 + 关闭 + 点阵线
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=16, pady=(12, 0))
        self._head_icon = None
        try:
            icon_path = Path(__file__).resolve().parent.parent / "素材" / "头像" / "小牌_性格.png"
            if icon_path.is_file():
                self._head_icon = tk.PhotoImage(file=str(icon_path))
                tk.Label(head, image=self._head_icon, bg=BG, bd=0).pack(
                    side="left", padx=(0, 9), pady=(6, 0))
        except tk.TclError:
            self._head_icon = None
        tk.Label(head, text="✦ 艾琳的性格表", bg=BG, fg=GOLD,
                 font=(FONT_T, 15, "bold")).pack(side="left")
        tk.Label(head, text="由记忆累积  ·  0–100，初始基线 50  ·  只影响说话气质，不等于事实/规则",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(12, 0), pady=(6, 0))
        _btn(head, "关闭", self._on_close).pack(side="right")
        _dotted_line(head, bg=BG).pack(side="bottom", fill="x", pady=(8, 6))

        # ---------- 状态卡：短期心情 + 是否真的注入下一句
        slot = getattr(self.app, "active_slot", None) or "未接入存档"
        card, body, _ = self._card(
            self, "当前状态",
            f"存档 {slot}  ·  短期心情与长期性格分开算")
        card.pack(fill="x", padx=16, pady=(0, 8))
        self.mood_label = tk.Label(
            body, text="短期心情：精力 60/100 · 平常 ｜ 心情 60/100 · 平常 ｜ 紧张 30/100 · 平常",
            bg=PANEL, fg=TEAL, font=(FONT, 9), anchor="w", justify="left")
        self.mood_label.pack(fill="x")
        self.sub = tk.Label(body, text="语气注入：读取中…", bg=PANEL, fg=MUTED,
                            font=(FONT, 8), anchor="w", justify="left")
        self.sub.pack(fill="x", pady=(3, 0))

        # ---------- 主体：左雷达 / 右六维
        main = tk.Frame(self, bg=BG)
        main.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        left = tk.Frame(main, bg=BG)
        left.pack(side="left", fill="both")
        radar_card, rbody, _ = self._card(
            left, "六角倾向", "越靠外越明显  ·  金虚线 = 50 中性基线")
        radar_card.pack(fill="both", expand=True)
        self.radar = tk.Canvas(rbody, width=404, height=352, bg=PANEL,
                               highlightthickness=0, bd=0)
        self.radar.pack()
        tk.Label(rbody, text="外圈 = 100 ｜ 金虚线 = 50 ｜ 中心 = 0", bg=PANEL,
                 fg=DIM, font=(FONT, 8)).pack(pady=(2, 0))
        tk.Label(rbody, text="每个顶点是一个维度，越靠外越明显。分值是记忆里的情绪影响按重要度累积；"
                             "手动 −/+ 只改这一存档的性格表，不动记忆原文与核心规则。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left",
                 wraplength=380).pack(fill="x", pady=(10, 0))

        right = tk.Frame(main, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))
        dim_card, dbody, _ = self._card(
            right, "维度 / 当前倾向 / 手动修正",
            "记忆影响按重要度累积  ·  手动 −/+ 只动这一存档")
        dim_card.pack(fill="both", expand=True)

        for dim in personality.DIMENSIONS:
            key = dim["key"]
            box = tk.Frame(dbody, bg=LINE, padx=1, pady=1)
            box.pack(fill="x", pady=(0, 6))
            row = tk.Frame(box, bg=PANEL2)
            row.pack(fill="x")
            # 左端一条状态色条，和记忆簿列表同一手法
            bar = tk.Frame(row, bg=MUTED, width=3)
            bar.pack(side="left", fill="y")
            inner = tk.Frame(row, bg=PANEL2)
            inner.pack(side="left", fill="both", expand=True, pady=4, padx=(9, 8))
            top = tk.Frame(inner, bg=PANEL2)
            top.pack(fill="x")
            tk.Label(top, text=dim["name"],
                     bg=PANEL2, fg=TEAL, width=4, anchor="w",
                     font=(FONT_T, 11, "bold")).pack(side="left")
            value = tk.Label(top, text="50 · 均衡", bg=PANEL2, fg=TEXT, anchor="w",
                             font=(FONT_T, 10, "bold"))
            value.pack(side="left", padx=(2, 8))
            _btn(top, "＋", lambda k=key: self._adjust(k, 5)).pack(side="right")
            _btn(top, "−", lambda k=key: self._adjust(k, -5)).pack(side="right", padx=(0, 3))
            detail = tk.Label(inner, text="", bg=PANEL2, fg=DIM, font=(FONT, 8),
                              anchor="w", justify="left", wraplength=470)
            detail.pack(fill="x", pady=(1, 0))
            self.rows[key] = {"value": value, "detail": detail, "bar": bar}

        # ---------- 人格锚点卡
        anc_card, abody, _ = self._card(
            self, "长期人格锚点（旅人亲自指定，长存不过期）",
            "每行一条，最多 8 条、每条 100 字；只影响说话气质，不改事实和只读边界",
            button={"text": "保存人格锚点", "command": self._save_anchors, "accent": True})
        anc_card.pack(fill="x", padx=16, pady=(0, 8))
        box, self.anchor_text = _pix_text(abody, height=3)
        box.pack(fill="x")
        anchors_now = self.pstore.anchors()
        if anchors_now:
            self.anchor_text.insert("1.0", "\n".join(anchors_now))
        tk.Label(abody, text="保存后从下一句对话起生效；随当前存档的 personality.json 单独保存。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), anchor="w").pack(fill="x", pady=(5, 0))

        # ---------- 页脚
        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=16, pady=(0, 10))
        tk.Label(foot, text="记忆影响 = 每条记忆的 impact × (0.4 + 0.6 × 重要度)，累计后与手动修正相加并限制在 5–95；"
                            "当前性格会作为一段语气提示发给对话 AI，不改事实、资料开关或只读边界。",
                 bg=BG, fg=DIM, font=(FONT, 8), justify="left",
                 wraplength=740).pack(side="left")
        _btn(foot, "清除手动修正", self._reset).pack(side="right")
        _btn(foot, "刷新", self.refresh).pack(side="right", padx=(0, 6))

    # ------------------------------------------------------------------ 雷达
    def _draw_radar(self, prof):
        """六角雷达：网格环 + 50 中性基线 + 当前分值多边形。"""
        c = self.radar
        c.delete("all")
        dims = personality.DIMENSIONS
        n = max(3, len(dims))
        W = int(float(c.cget("width")))
        H = int(float(c.cget("height")))
        cx, cy = W / 2.0, H / 2.0 + 2
        R = min(W, H) / 2.0 - 62
        angles = [(-90.0 + 360.0 * i / n) for i in range(n)]

        def pt(frac, deg):
            rad = math.radians(deg)
            return (cx + math.cos(rad) * R * frac, cy + math.sin(rad) * R * frac)

        for frac in (0.2, 0.4, 0.6, 0.8, 1.0):
            pts = []
            for deg in angles:
                pts.extend(pt(frac, deg))
            c.create_polygon(pts, outline=GRID, fill="", width=1)

        for deg in angles:
            x, y = pt(1.0, deg)
            c.create_line(cx, cy, x, y, fill=GRID)

        pts50 = []
        for deg in angles:
            pts50.extend(pt(0.5, deg))

        scores = [int(prof["values"].get(d["key"], 50)) for d in dims]
        dev = max(abs(s - 50) for s in scores) if scores else 0
        pts_d = []
        for i, s in enumerate(scores):
            pts_d.extend(pt(max(0.0, min(1.0, s / 100.0)), angles[i]))
        fill = FILL_HI if dev >= 5 else FILL_LO
        c.create_polygon(pts_d, fill=fill, outline=TEAL, width=2)
        # 50 基线画在填充之后，保证被填充色盖住的那半圈也看得见。
        c.create_polygon(pts50, outline=GOLD, fill="", width=1, dash=(4, 3))

        for i, dim in enumerate(dims):
            s = scores[i]
            vx, vy = pt(max(0.0, min(1.0, s / 100.0)), angles[i])
            c.create_oval(vx - 3, vy - 3, vx + 3, vy + 3, fill=TEAL, outline=PANEL)
            lx, ly = pt(1.0, angles[i])
            cos_a = math.cos(math.radians(angles[i]))
            sin_a = math.sin(math.radians(angles[i]))
            ax = lx + (16 if cos_a > 0.25 else (-16 if cos_a < -0.25 else 0))
            ay = ly + (13 if sin_a > 0.25 else (-13 if sin_a < -0.25 else 0))
            anchor = "w" if cos_a > 0.25 else ("e" if cos_a < -0.25 else "center")
            c.create_text(ax, ay, text=f"{dim['name']} {s}", anchor=anchor,
                          fill=TEXT, font=(FONT_T, 9, "bold"))

    # ------------------------------------------------------------------ 行为
    def _adjust(self, key, delta):
        try:
            self.pstore.adjust(key, delta)
            self.refresh()
        except Exception as e:
            self.sub.configure(text="手动修正失败：" + str(e)[:120], fg=ROSE)

    def _reset(self):
        try:
            self.pstore.reset_manual()
            self.refresh()
        except Exception as e:
            self.sub.configure(text="清除失败：" + str(e)[:120], fg=ROSE)

    def _save_anchors(self):
        try:
            raw = self.anchor_text.get("1.0", "end")
            saved = self.pstore.set_anchors(raw.splitlines())
            self.anchor_text.delete("1.0", "end")
            self.anchor_text.insert("1.0", "\n".join(saved))
            self.sub.configure(text=f"长期人格锚点已保存 {len(saved)} 条（生效于下一句对话）。", fg=TEAL)
        except Exception as e:
            self.sub.configure(text="人格锚点保存失败：" + str(e)[:120], fg=ROSE)

    def refresh(self):
        if not self.winfo_exists():
            return
        try:
            mems = self.app.memory_store.all_memories() if self.app.memory_store is not None else []
            # 已遗忘的记忆不再计入当前性格；记忆簿里仍保留原文供旅人翻看。
            mems = memory_store.ai_visible_memories(mems, getattr(self.app, "state", None))
            prof = self.pstore.profile(mems)
            self._profile = prof
            for dim in personality.DIMENSIONS:
                key = dim["key"]
                score = int(prof["values"].get(key, 50))
                md = float(prof["memory_delta"].get(key, 0.0))
                man = float(prof["manual"].get(key, 0.0))
                direction = personality.direction_label(score, dim)
                r = self.rows[key]
                if direction == "均衡":
                    color, bar = TEXT, MUTED
                else:
                    color = GOLD if score > 50 else BLUE
                    bar = GOLD_SOFT if score > 50 else "#4b7f92"
                r["value"].configure(
                    text=(f"{score} · 偏{direction}" if direction != "均衡" else f"{score} · 均衡"),
                    fg=color)
                try:
                    r["bar"].configure(bg=bar)
                except tk.TclError:
                    pass
                contribs = prof["contributors"].get(key, [])
                if contribs:
                    top_names = "、".join(f"{x['title']} {x['delta']:+.1f}" for x in contribs[:2])
                    src = "  ·  主要来自：" + (top_names + ("…" if len(contribs) > 2 else ""))
                else:
                    src = "  ·  暂无带性格影响的记忆"
                r["detail"].configure(
                    text=f"记忆影响 {md:+.1f} ｜ 手动修正 {man:+.1f}{src}")
            self._draw_radar(prof)
            try:
                if getattr(self.app, "mood_store", None) is not None:
                    self.mood_label.configure(text=self.app.mood_store.display_line())
                else:
                    self.mood_label.configure(text="短期心情：等待接入存档…")
            except Exception:
                self.mood_label.configure(text="短期心情：暂时读取不到")
            # 把「有没有真正注入下一句」说清楚：数值 51 不代表已经改变语气。
            # 与引擎同一个 format_prompt 判定（偏离至少 ±5，或有人工锚点）。
            anchors = []
            try:
                anchors = self.pstore.anchors()
            except Exception:
                pass
            active = bool(personality.format_prompt(prof, anchors))
            if active:
                hint = "已生效：偏差 ≥5 分的维度/长期锚点会注入下一句的语气提示。"
            else:
                hint = "当前未注入：六维都在 50±4 以内且没有长期锚点，所以她仍按中性语气说话（属正常阈值，不是连接断开）。"
            slot = getattr(self.app, "active_slot", None) or "未接入存档"
            self.sub.configure(text=hint, fg=TEAL if active else MUTED)
        except Exception as e:
            self.sub.configure(text="性格表读取失败：" + str(e)[:120], fg=ROSE)
