# -*- coding: utf-8 -*-
"""艾琳的衣柜：长期衣柜区 + 临时状态区 + 草稿确认。

界面上一律调 ClothingState.apply_event（source="ui"），
和对话里的 [[CLOTH:…]] 是同一套状态、同一套校验，没有第二套。
"""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import base64
import copy
from pathlib import Path

import font_setup

import clothing_icons
from clothing_state import SLOT_NAMES, SLOT_ORDER

try:
    from PIL import Image, ImageTk, ImageEnhance
    _PIL_OK = True
except Exception:
    Image = ImageTk = ImageEnhance = None
    _PIL_OK = False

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
GREEN = "#7fe08f"
# 像素风装饰：标题下点阵细线的明暗两色，与主界面卡片保持同一套颗粒
PX_GOLD = "#c9a86c"
PX_DIM = "#2f4a45"
PX_SPARK = "#7d6a44"
FONT = "Microsoft YaHei UI"
FONT_T = "Microsoft YaHei UI"

ROOT = Path(__file__).resolve().parent.parent
PORTRAIT_ASSET = ROOT / "素材" / "界面" / "衣柜_艾琳_像素全身.png"
PORTRAIT_MAID = ROOT / "素材" / "界面" / "衣柜_艾琳_像素全身_女仆装.png"
PORTRAIT_SWIM = ROOT / "素材" / "界面" / "衣柜_艾琳_像素全身_泳装.png"
PORTRAIT_FALLBACK = ROOT / "素材" / "头像" / "艾琳_像素.png"
# 更衣台立绘可切换的多套图：点「换图」在它们之间轮转（文件不存在会自动跳过）
PORTRAIT_OPTIONS = (
    ("默认装", PORTRAIT_ASSET),
    ("女仆装", PORTRAIT_MAID),
    ("泳装套", PORTRAIT_SWIM),
)
# 更衣台的动态立绘：套图名 → 逐帧目录（无此目录或没帧就回退成静态图）
PORTRAIT_ANIM_DIRS = {
    "默认装": ROOT / "素材" / "像素" / "衣柜展示" / "256",
    "女仆装": ROOT / "素材" / "像素" / "衣柜展示_女仆装" / "256",
    "泳装套": ROOT / "素材" / "像素" / "衣柜展示_泳装" / "256",
}
PORTRAIT_ANIM_MS = 42          # 24fps，和像素素材的节奏一致
PORTRAIT_BOX = (214, 342)      # 更衣台画布尺寸，动态帧按整数倍最近邻放大塞进这个框

# 各分区暖黄手绘底纹（压暗后铺在面板底层，文字与卡片压在上面）
BG_DIR = ROOT / "素材" / "界面" / "衣柜背景"
PANEL_BG_ART = {
    "stage":   BG_DIR / "衣柜_背景_更衣台.png",
    "base":    BG_DIR / "衣柜_背景_长期衣柜.png",
    "list":    BG_DIR / "衣柜_背景_衣柜清单.png",
    "temp":    BG_DIR / "衣柜_背景_临时状态.png",
    "pending": BG_DIR / "衣柜_背景_待获取.png",
    "draft":   BG_DIR / "衣柜_背景_穿戴草稿.png",
    "log":     BG_DIR / "衣柜_背景_最近事件.png",
}

CONF_LABEL = {"high": "高", "medium": "中", "low": "低", "unknown": "未识别"}


def _btn(parent, text, command, accent=False, fg=None, width=None):
    kw = dict(text=text, command=command,
              bg=GOLD if accent else PANEL2, fg=BG if accent else (fg or TEXT),
              activebackground=GOLD_SOFT if accent else PANEL3,
              activeforeground=BG if accent else GOLD,
              relief="flat", bd=0, highlightthickness=0, cursor="hand2",
              font=(FONT, 9), padx=10, pady=5)
    if width:
        kw["width"] = width
    return tk.Button(parent, **kw)


def _dotted_line(parent, height=4, padx=0):
    """标题下那条金色点阵细线：随父控件宽度重绘，颗粒和主界面卡片一致。"""
    cvs = tk.Canvas(parent, bg=PANEL, bd=0, highlightthickness=0, height=height,
                    takefocus=0)

    def _redraw(_event=None):
        w = cvs.winfo_width()
        if w <= 2:
            return
        cvs.delete("all")
        x = padx
        i = 0
        while x < w - padx - 3:
            cvs.create_rectangle(x, 1, x + 3, height - 1,
                                 fill=PX_GOLD if i % 4 == 0 else PX_DIM, outline="")
            x += 6
            i += 1

    cvs.bind("<Configure>", _redraw)
    cvs.after(60, _redraw)
    return cvs


def _photo_from_bytes(data, zoom=1):
    """把项目自己核验过的 32×32 PNG 字节变成 Tk 图；失败返回 None。"""
    try:
        photo = tk.PhotoImage(data=base64.b64encode(data).decode("ascii"))
        if zoom > 1:
            photo = photo.zoom(zoom, zoom)
        return photo
    except (tk.TclError, ValueError):
        return None


def _short_text(text, limit):
    text = str(text or "").strip()
    return text if len(text) <= limit else text[: max(1, limit - 1)] + "…"


def _input_entry(parent, var, width=40):
    return tk.Entry(parent, textvariable=var, bg=PANEL2, fg=TEXT, insertbackground=TEXT,
                    relief="flat", highlightthickness=1, highlightbackground=LINE,
                    highlightcolor=TEAL, font=(FONT, 9), width=width)


class PanelBg(tk.Canvas):
    """分区暖黄底纹：场景插画压暗、叠到深棕底色上；内容控件作为上层窗口压在上面。

    画布只负责画底图；内容 Frame 用 mount() 挂上来，随画布尺寸伸缩。
    底图带 "bg" 标签，重画时不会清掉上层内容窗口。
    """

    def __init__(self, parent, art, base=PANEL, scrim=176, dim=0.66, focus=(0.5, 0.42),
                 outline=True):
        super().__init__(parent, bg=base, bd=0,
                         highlightthickness=1 if outline else 0,
                         highlightbackground=LINE, takefocus=0)
        self._art = Path(art) if art and Path(art).is_file() else None
        self._base = base
        self._scrim = scrim
        self._dim = dim
        self._focus = focus
        self._src = None
        self._photo = None
        self._win_id = None
        self._job = None
        self.bind("<Configure>", self._schedule)

    def _schedule(self, _e=None):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(60, self._redraw)

    def _render(self, w, h):
        if not _PIL_OK:
            return None
        try:
            if self._src is None:
                im = Image.open(self._art).convert("RGB")
                if im.width > 1200:
                    im = im.resize((1200, max(1, int(im.height * 1200 / im.width))), Image.LANCZOS)
                self._src = im
            im = self._src
            scale = max(w / im.width, h / im.height)
            im = im.resize((max(w, int(im.width * scale + 0.5)),
                            max(h, int(im.height * scale + 0.5))), Image.BILINEAR)
            fx, fy = self._focus
            ox = int(min(max(fx * im.width - w / 2.0, 0), im.width - w))
            oy = int(min(max(fy * im.height - h / 2.0, 0), im.height - h))
            im = im.crop((ox, oy, ox + w, oy + h))
            im = ImageEnhance.Brightness(im).enhance(self._dim)
            im = ImageEnhance.Color(im).enhance(0.85)
            base_rgb = tuple(int(self._base[i:i + 2], 16) for i in (1, 3, 5))
            mask = Image.new("L", (160, 48), self._scrim).resize((w, h), Image.BILINEAR)
            im = Image.composite(Image.new("RGB", (w, h), base_rgb), im, mask)
            self._photo = ImageTk.PhotoImage(im)
            return self._photo
        except Exception:
            return None

    def _redraw(self):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4 or h < 4:
            return
        self.delete("bg")
        photo = self._render(w, h)
        if photo is not None:
            self.create_image(0, 0, anchor="nw", image=photo, tags="bg")

    def mount(self, frame, pad=10, fit_height=True):
        """把内容 Frame 挂到画布上；四周留 pad 让底纹透出，高度随内容伸缩。"""
        self._win_id = self.create_window(pad, pad, anchor="nw", window=frame)

        def _on_cfg(event):
            try:
                self.itemconfigure(self._win_id, width=event.width - 2 * pad)
                h = event.height - 2 * pad if fit_height else frame.winfo_reqheight()
                self.itemconfigure(self._win_id, height=h)
            except tk.TclError:
                pass

        def _on_child(_event):
            try:
                self.configure(height=frame.winfo_reqheight() + 2 * pad)
            except tk.TclError:
                pass

        self.bind("<Configure>", _on_cfg, add="+")
        frame.bind("<Configure>", _on_child, add="+")
        return frame


class ClothingWindow(tk.Toplevel):
    """非模态衣柜窗口；关掉不影响对话，所有改动已经落到 ClothingState。"""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.clothing = app.clothing
        self.title("艾琳的衣柜 · 三层状态（长期基准 / 临时状态 / 衣柜）")
        self.configure(bg=BG)
        self.geometry(font_setup.geom(self, 1340, 900))
        self.minsize(1100, 760)
        self._busy = False
        self._icon_photos = []
        self._portrait_photo = None
        self._portrait_index = 0  # 当前显示 PORTRAIT_OPTIONS 里的第几套
        self._stage_anim_job = None     # 更衣台逐帧动画的 after 句柄
        self._stage_anim_item = None    # 画布上那张图的 item id
        self._stage_anim_photos = []    # 当前正在播的帧
        self._stage_anim_index = 0
        self._stage_anim_dir = ""       # 当前在播的逐帧目录，用来判断要不要重启
        self._stage_frame_cache = {}    # (目录, 目标尺寸) → 缩放好的帧，切回来不用重读
        self._item_dialog = None
        self._status_var = tk.StringVar(value="临时状态只在这次连续对话里有效；回退时回到当前长期基准。")
        self._status_label = None
        self._draft_entries = {}
        self._build()
        self.refresh()
        if getattr(self.clothing, "load_error", ""):
            self._status(self.clothing.load_error, ROSE)
        elif not self.clothing.enabled:
            self._status("衣物功能已关闭（配置 enabled=false）：当前只读，不注入提示词，也不会执行穿脱操作。",
                         GOLD_SOFT)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<MouseWheel>", self._on_wardrobe_wheel, add="+")

    # ------------------------------------------------------------------ 布局
    def _section_head(self, parent, title, button=None, padx=12, sub=None):
        """分区标题：金色 ✦ + 标题 + 可选右侧按钮，底下跟一条金色点阵细线。

        button: 可选 dict(text=, command=, fg=, accent=)，按钮在标题行内部创建。
        返回右侧按钮控件（没有则 None），便于后续改状态/文案。
        """
        head = tk.Frame(parent, bg=PANEL)
        head.pack(fill="x", padx=padx, pady=(10, 2))
        row = tk.Frame(head, bg=PANEL)
        row.pack(fill="x")
        tk.Label(row, text="✦", bg=PANEL, fg=PX_SPARK,
                 font=(FONT, 10, "bold")).pack(side="left")
        tk.Label(row, text=title, bg=PANEL, fg=GOLD, font=(FONT_T, 11, "bold"),
                anchor="w").pack(side="left", padx=(6, 0))
        if sub:
            tk.Label(row, text=sub, bg=PANEL, fg=MUTED, font=(FONT, 8),
                     anchor="w").pack(side="left", padx=(8, 0))
        head_btn = None
        if button:
            head_btn = _btn(row, button["text"], button["command"],
                            fg=button.get("fg"), accent=button.get("accent", False))
            head_btn.pack(side="right")
        _dotted_line(head).pack(fill="x", pady=(5, 2))
        return head_btn

    def _build(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=16, pady=(12, 6))
        tk.Label(head, text="✦ 艾琳的衣柜", bg=BG, fg=GOLD,
                 font=(FONT_T, 15, "bold")).pack(side="left")
        tk.Label(head, text="长期衣柜只显示基准穿戴；临时穿脱不写进基准",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(12, 0), pady=(6, 0))
        _btn(head, "关闭", self.close).pack(side="right")
        _dotted_line(head, padx=0).pack(side="bottom", fill="x", pady=(6, 0))

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(4, 6))
        # 左侧更衣台：给像素小人全身立绘预留固定位置；没有终稿时用像素头像占位。
        stage = PanelBg(body, PANEL_BG_ART["stage"], focus=(0.5, 0.5))
        stage.pack(side="left", fill="y")
        stage.pack_propagate(False)
        self._stage = stage
        self._portrait_switch_btn = self._section_head(
            stage, "更衣台",
            button={"text": "换图 ⇄", "command": self._cycle_portrait, "fg": TEAL})
        self._portrait_sub = tk.Label(stage, text="艾琳 · 像素小人全身像", bg=PANEL, fg=TEXT,
                                      font=(FONT, 9), anchor="w")
        self._portrait_sub.pack(fill="x", padx=12, pady=(1, 0))
        self._portrait_canvas = tk.Canvas(stage, width=214, height=342, bg="#101a18",
                                         bd=0, highlightthickness=0)
        self._portrait_canvas.pack(padx=12, pady=(8, 6))
        self._paint_stage_frame()
        self._portrait_hint = tk.Label(stage, text="", bg=PANEL, fg=MUTED, font=(FONT, 8),
                                       wraplength=214, justify="left", anchor="w")
        self._portrait_hint.pack(fill="x", padx=12)
        _dotted_line(stage).pack(fill="x", padx=12, pady=8)
        tk.Label(stage, text="当前长期基准外观", bg=PANEL, fg=GOLD,
                 font=(FONT, 9, "bold"), anchor="w").pack(fill="x", padx=12)
        self._stage_outfit = tk.Label(stage, text="", bg=PANEL, fg=TEXT, font=(FONT, 9),
                                      wraplength=214, justify="left", anchor="w")
        self._stage_outfit.pack(fill="x", padx=12, pady=(2, 8))
        left = PanelBg(body, PANEL_BG_ART["list"])
        left.pack(side="left", fill="both", expand=True, padx=(12, 0))
        right = PanelBg(body, PANEL_BG_ART["log"])
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))

        # ---------------- 左：长期衣柜 + 衣柜清单
        self._section_head(left, "① 长期衣柜（写入配置，持久）")
        base_bg, self._base_wrap = self._section_band(left, "base")
        base_bg.pack(fill="x", padx=12)

        self._section_head(left, "② 衣柜清单",
                           button={"text": "＋ 添加衣物", "command": self._open_add_item,
                                   "accent": True})

        wardrobe_area = tk.Frame(left, bg=PANEL)
        wardrobe_area.pack(fill="both", expand=True, padx=(12, 6), pady=(4, 10))
        self._wardrobe_canvas = tk.Canvas(wardrobe_area, bg=PANEL, bd=0, highlightthickness=0,
                                          yscrollincrement=36)
        try:
            style = ttk.Style(self)
            style.theme_use("clam")
            style.configure(
                "Closet.Vertical.TScrollbar", troughcolor=PANEL, background=LINE,
                darkcolor=LINE, lightcolor=LINE, bordercolor=PANEL, arrowcolor=GOLD_SOFT,
                gripcount=0, arrowsize=11)
            self._wardrobe_scroll = ttk.Scrollbar(
                wardrobe_area, orient="vertical", command=self._wardrobe_canvas.yview,
                style="Closet.Vertical.TScrollbar")
        except tk.TclError:
            self._wardrobe_scroll = tk.Scrollbar(wardrobe_area, orient="vertical",
                                                 command=self._wardrobe_canvas.yview)
        self._wardrobe_canvas.configure(yscrollcommand=self._wardrobe_scroll.set)
        self._wardrobe_canvas.pack(side="left", fill="both", expand=True)
        self._wardrobe_scroll.pack(side="right", fill="y", padx=(4, 0))
        self._wardrobe_wrap = tk.Frame(self._wardrobe_canvas, bg=PANEL)
        self._wardrobe_window = self._wardrobe_canvas.create_window(
            (0, 0), window=self._wardrobe_wrap, anchor="nw")
        self._wardrobe_wrap.bind("<Configure>", self._on_wardrobe_configure)
        self._wardrobe_canvas.bind("<Configure>", self._on_wardrobe_canvas_configure)

        # ---------------- 右：临时状态 + 待获取 + 草稿 + 日志
        self._section_head(right, "③ 临时状态（只在本次会话内存里）")
        temp_bg, self._temp_wrap = self._section_band(right, "temp")
        temp_bg.pack(fill="x", padx=12)

        self._pending_clear_btn = self._section_head(
            right, "④ 待获取清单（想要但衣柜里还没有）",
            button={"text": "全部移除", "command": self._clear_all_pending, "fg": ROSE})
        pending_bg, self._pending_wrap = self._section_band(right, "pending")
        pending_bg.pack(fill="x", padx=12, pady=(2, 0))

        self._draft_btn = self._section_head(
            right, "⑤ 初始穿戴草稿（要确认才写基准）",
            button={"text": "从人物图识别", "command": self._recognize})
        draft_bg, self._draft_wrap = self._section_band(right, "draft")
        draft_bg.pack(fill="x", padx=12, pady=(4, 0))

        self._section_head(right, "⑥ 最近事件")
        log_bg, self._log_wrap = self._section_band(right, "log")
        log_bg.pack(fill="both", expand=True, padx=12, pady=(2, 8))

        foot = tk.Frame(self, bg=BG)
        foot.pack(fill="x", padx=16, pady=(0, 12))
        self._status_label = tk.Label(foot, textvariable=self._status_var, bg=BG, fg=MUTED,
                                      font=(FONT, 9), anchor="w", wraplength=820, justify="left")
        self._status_label.pack(side="left")
        _btn(foot, "恢复基准穿戴", self._reset_now, fg=TEAL).pack(side="right")

    def _section_band(self, parent, art_key):
        """一个分区底纹带：PanelBg 画布 + 内部内容 Frame，行/卡片挂在内容 Frame 上。"""
        bg = PanelBg(parent, PANEL_BG_ART[art_key], outline=False)
        inner = tk.Frame(bg, bg=PANEL)
        bg.mount(inner)
        return bg, inner

    # ------------------------------------------------------------------ 刷新
    def _clear(self, wrap):
        for child in wrap.winfo_children():
            child.destroy()

    def refresh(self):
        if not self.winfo_exists():
            return
        self._refresh_baseline()
        self._refresh_wardrobe()
        self._refresh_temp()
        self._refresh_pending()
        self._refresh_draft()
        self._refresh_log()
        self._refresh_portrait()

    def _cycle_portrait(self):
        """在 PORTRAIT_OPTIONS 里切到下一套有图的立绘。"""
        total = len(PORTRAIT_OPTIONS)
        for step in range(1, total + 1):
            idx = (self._portrait_index + step) % total
            if PORTRAIT_OPTIONS[idx][1].is_file():
                self._portrait_index = idx
                break
        else:
            self._status("素材\\界面 里没有可切换的全身立绘。", ROSE)
            return
        self._refresh_portrait()
        label = PORTRAIT_OPTIONS[self._portrait_index][0]
        self._status(f"更衣台立绘已切到「{label}」。")

    # ------------------------------------------------------------ 更衣台动画
    def _stop_stage_anim(self):
        """停掉逐帧播放；窗口关掉或切静态图时都要调用，否则 after 会往已销毁的画布上画。"""
        if self._stage_anim_job is not None:
            try:
                self.after_cancel(self._stage_anim_job)
            except (tk.TclError, ValueError):
                pass
            self._stage_anim_job = None
        self._stage_anim_item = None
        self._stage_anim_photos = []
        self._stage_anim_index = 0
        self._stage_anim_dir = ""

    def _stage_frames(self, frame_dir):
        """把一整套帧读进内存：先按整套帧共用的透明边界裁一次，再最近邻放大到框内。

        放大倍数够 2 倍时用整数倍，像素块四四方方；只差一点点（1.x 倍）就按框贴合缩放，
        不然小人会小一大截。整套帧用同一套缩放参数，播放时不会忽大忽小。
        """
        key = (str(frame_dir), PORTRAIT_BOX)
        cached = self._stage_frame_cache.get(key)
        if cached is not None:
            return cached
        from PIL import Image, ImageTk

        files = sorted(frame_dir.glob("*.png"))
        if not files:
            self._stage_frame_cache[key] = []
            return []
        raw = [Image.open(p).convert("RGBA") for p in files]
        # 整套帧取一个共用边界，逐帧裁剪会让小人在画布里上下抖
        boxes = [im.getbbox() for im in raw]
        boxes = [b for b in boxes if b]
        if not boxes:
            self._stage_frame_cache[key] = []
            return []
        left = min(b[0] for b in boxes)
        top = min(b[1] for b in boxes)
        right = max(b[2] for b in boxes)
        bottom = max(b[3] for b in boxes)
        box_w, box_h = max(1, right - left), max(1, bottom - top)
        max_scale = min(PORTRAIT_BOX[0] / box_w, PORTRAIT_BOX[1] / box_h)
        zoom = int(max_scale)
        if zoom >= 2:
            size = (box_w * zoom, box_h * zoom)
        else:
            size = (max(1, int(box_w * max_scale)), max(1, int(box_h * max_scale)))
        photos = []
        for im in raw:
            tile = im.crop((left, top, right, bottom))
            if tile.size != size:
                tile = tile.resize(size, Image.Resampling.NEAREST)
            photos.append(ImageTk.PhotoImage(tile))
        self._stage_frame_cache[key] = photos
        return photos

    def _paint_stage_frame(self):
        """更衣台立绘框：外黑线 + 内暗绿线 + 四角金括号 + 上下像素点，和顶栏小牌同一套语言。"""
        c = self._portrait_canvas
        try:
            c.delete("stage_frame")
        except tk.TclError:
            return
        w, h = PORTRAIT_BOX
        edge, inner, mark = "#070d0c", "#3f5c54", "#c9a86c"
        c.create_rectangle(0, 0, w - 1, h - 1, outline=edge, tags="stage_frame")
        c.create_rectangle(1, 1, w - 2, h - 2, outline=inner, tags="stage_frame")
        # 四角括号：两像素粗的 L 形，比整圈亮边更像素，也不抢立绘
        arm = 18
        for left in (True, False):
            for top in (True, False):
                x = 5 if left else w - 6
                y = 5 if top else h - 6
                dx = arm if left else -arm
                dy = arm if top else -arm
                c.create_line(x, y, x + dx, y, fill=mark, width=2, tags="stage_frame")
                c.create_line(x, y, x, y + dy, fill=mark, width=2, tags="stage_frame")
                # 括号折角处点一颗 2×2 铆钉，跟顶栏小牌的四角呼应
                rx = x - 1 if left else x
                ry = y - 1 if top else y
                c.create_rectangle(rx, ry, rx + 1, ry + 1, fill="#7d6a44", outline="",
                                   tags="stage_frame")
        # 上下边中央各排三点，像缝在边框上的针脚
        for i in (-1, 0, 1):
            px = w // 2 + i * 6
            c.create_rectangle(px, 0, px + 2, 1, fill=mark, outline="",
                               tags="stage_frame")
            c.create_rectangle(px, h - 2, px + 2, h - 1, fill=mark, outline="",
                               tags="stage_frame")
        try:
            c.tag_raise("stage_frame")
        except tk.TclError:
            pass

    def _play_stage_anim(self, frame_dir):
        """在更衣台画布上循环播逐帧动画。"""
        photos = self._stage_frames(frame_dir)
        if not photos:
            return False
        canvas = self._portrait_canvas
        self._stage_anim_photos = photos
        self._stage_anim_index = 0
        self._stage_anim_dir = str(frame_dir)
        self._stage_anim_item = canvas.create_image(
            PORTRAIT_BOX[0] // 2, PORTRAIT_BOX[1] // 2, image=photos[0], tags="stage_anim")

        def _tick():
            self._stage_anim_job = None
            if not self._stage_anim_photos or self._stage_anim_item is None:
                return
            try:
                if not canvas.winfo_exists():
                    return
                canvas.itemconfigure(self._stage_anim_item,
                                     image=self._stage_anim_photos[self._stage_anim_index])
            except tk.TclError:
                return
            self._stage_anim_index = (self._stage_anim_index + 1) % len(self._stage_anim_photos)
            self._stage_anim_job = self.after(PORTRAIT_ANIM_MS, _tick)

        self._stage_anim_job = self.after(PORTRAIT_ANIM_MS, _tick)
        return True

    def _refresh_portrait(self):
        """显示当前选中的像素全身图；这套图有逐帧素材就播动画，否则用静态图。"""
        parts = []
        for slot in ("hat", "top", "outer", "cloak", "bottom", "shoes"):
            item_id = self.clothing.baseline.get(slot)
            if item_id:
                parts.append(f"{SLOT_NAMES[slot]}  {self.clothing.item_name(item_id)}")
        self._stage_outfit.configure(text="\n".join(parts) if parts else "（基准为空）")
        # 同一套动画已经在播就别重启：refresh() 会被每次穿戴/换衣事件调到，
        # 一重启就永远停在第 0 帧，看着像没在动。
        running_label = PORTRAIT_OPTIONS[self._portrait_index][0]
        running_dir = PORTRAIT_ANIM_DIRS.get(running_label)
        if (running_dir is not None and self._stage_anim_item is not None
                and self._stage_anim_job is not None
                and self._stage_anim_dir == str(running_dir)):
            self._portrait_sub.configure(
                text=f"艾琳 · 像素小人全身像 · {running_label} · 动态循环")
            self._portrait_switch_btn.configure(state="normal")
            return
        self._stop_stage_anim()
        self._portrait_photo = None
        self._portrait_canvas.delete("all")
        # 候选顺序：当前选中的那套 → 其它套 → 像素头像占位
        candidates = []
        for offset in range(len(PORTRAIT_OPTIONS)):
            idx = (self._portrait_index + offset) % len(PORTRAIT_OPTIONS)
            candidates.append((PORTRAIT_OPTIONS[idx][1], PORTRAIT_OPTIONS[idx][0], idx))
        candidates.append((PORTRAIT_FALLBACK, "", None))
        shown_label = ""
        shown_index = None
        shown_anim = False
        for candidate, label, idx in candidates:
            # 有逐帧素材就先播动画，动画放不出来再退回同一套的静态图
            anim_dir = PORTRAIT_ANIM_DIRS.get(label)
            if label and anim_dir is not None and anim_dir.is_dir():
                try:
                    if self._play_stage_anim(anim_dir):
                        shown_label = label
                        shown_index = idx
                        shown_anim = True
                        break
                except (ImportError, OSError, ValueError, tk.TclError):
                    self._stop_stage_anim()
                    self._portrait_canvas.delete("all")
            if not candidate.is_file():
                continue
            try:
                from PIL import Image, ImageTk
                with Image.open(candidate) as source:
                    image = source.convert("RGBA")
                    # 像素画缩小用 BOX（按块取平均）：块边整齐，又不会糊成渐变
                    image.thumbnail((214, 342), Image.Resampling.BOX)
                    photo = ImageTk.PhotoImage(image)
                self._portrait_photo = photo
                self._portrait_canvas.create_image(107, 171, image=photo)
                shown_label = label
                shown_index = idx
                break
            except (ImportError, OSError, ValueError, tk.TclError):
                continue
        if shown_index is not None:
            # 选中的图缺失时，静默回退到其它套图，索引也跟着对齐，按钮再点不会跳空
            self._portrait_index = shown_index
        names = " / ".join(label for label, path in PORTRAIT_OPTIONS if path.is_file())
        if shown_label:
            tag = " · 动态循环" if shown_anim else ""
            self._portrait_sub.configure(text=f"艾琳 · 像素小人全身像 · {shown_label}{tag}")
            self._portrait_switch_btn.configure(state="normal")
            if shown_anim:
                self._portrait_hint.configure(
                    text=f"可切换：{names}。点右上角「换图 ⇄」切下一套。\n"
                         f"当前这套在循环播放逐帧动画（素材\\像素\\衣柜展示）。")
            else:
                self._portrait_hint.configure(
                    text=f"可切换：{names}。点右上角「换图 ⇄」切下一套。\n"
                         f"换新图：放进 素材\\界面 并按约定命名。")
        elif self._portrait_photo is not None:
            self._portrait_sub.configure(text="艾琳 · 像素小人全身像")
            self._portrait_switch_btn.configure(state="disabled")
            self._portrait_hint.configure(
                text="全身立绘预留位：当前暂用像素头像占位。\n"
                     "终稿放至 素材\\界面\\衣柜_艾琳_像素全身.png，重开衣柜即可显示。")
        else:
            self._portrait_sub.configure(text="艾琳 · 像素小人全身像")
            self._portrait_switch_btn.configure(state="disabled")
            self._portrait_canvas.create_text(
                107, 171, text="艾琳\n像素小人全身立绘预留位", fill=MUTED,
                font=(FONT, 10, "bold"), justify="center")
            self._portrait_hint.configure(
                text="素材\\界面\\衣柜_艾琳_像素全身.png\n放入后重开衣柜即可显示。")
        self._paint_stage_frame()

    def _refresh_baseline(self):
        self._clear(self._base_wrap)
        baseline = self.clothing.baseline
        for slot in SLOT_ORDER:
            row = tk.Frame(self._base_wrap, bg=PANEL)
            row.pack(fill="x", pady=3)
            tk.Label(row, text=SLOT_NAMES[slot], bg=PANEL, fg=MUTED, width=7, anchor="w",
                     font=(FONT, 9)).pack(side="left", padx=(2, 0))
            item_id = baseline.get(slot)
            name = self.clothing.item_name(item_id) if item_id else "（空）"
            tk.Label(row, text=name, bg=PANEL, fg=TEXT if item_id else DIM, width=13, anchor="w",
                     font=(FONT, 9, "bold" if item_id else "normal")).pack(side="left")
            _btn(row, "长期换下", lambda s=slot: self._clear_long(s), fg=ROSE).pack(side="right")
            _btn(row, "长期换上…", lambda s=slot: self._choose_item(s), fg=TEAL).pack(side="right",
                                                                                    padx=(0, 6))

    def _refresh_wardrobe(self):
        self._clear(self._wardrobe_wrap)
        self._icon_photos.clear()
        items = self.clothing.wardrobe
        if not items:
            tk.Label(self._wardrobe_wrap, text="衣柜是空的。", bg=PANEL, fg=DIM,
                     font=(FONT, 9)).pack(anchor="w")
            return
        baseline_ids = set(self.clothing.baseline.values())
        for index, item in enumerate(items):
            card = tk.Frame(self._wardrobe_wrap, bg=PANEL, highlightthickness=1,
                            highlightbackground=LINE_SOFT, highlightcolor=LINE_SOFT)
            card.pack(fill="x", pady=(0, 10), padx=(0, 2))
            top = tk.Frame(card, bg=PANEL)
            top.pack(fill="x", padx=10, pady=(8, 2))

            photo = None
            try:
                icon_name = clothing_icons.normalize_icon_name(item.get("icon"))
                if icon_name:
                    path = clothing_icons.icon_path(icon_name, self.clothing.icon_dir)
                    if path is not None:
                        photo = tk.PhotoImage(file=str(path))
            except (AttributeError, OSError, tk.TclError):
                photo = None
            if photo is not None:
                self._icon_photos.append(photo)
                tk.Label(top, image=photo, bg=PANEL, bd=0).pack(side="left", padx=(0, 8))
            else:
                placeholder = tk.Canvas(top, width=32, height=32, bg=PANEL,
                                        highlightthickness=0, bd=0)
                placeholder.create_text(16, 16, text="衣", fill=DIM, font=(FONT, 9))
                placeholder.pack(side="left", padx=(0, 8))

            textbox = tk.Frame(top, bg=PANEL)
            textbox.pack(side="left", fill="x", expand=True)
            wearing = "  ·  当前长期穿戴" if item.get("id") in baseline_ids else ""
            tk.Label(textbox, text=f"{item.get('name', '')}{wearing}", bg=PANEL, fg=GOLD,
                     font=(FONT, 10, "bold"), anchor="w").pack(fill="x")
            slots = "、".join(SLOT_NAMES.get(s, s) for s in item.get("slots") or [])
            info = item.get("info") if isinstance(item.get("info"), dict) else {}
            meta = slots or "未设类型"
            if info.get("material"):
                meta += "  ·  材质：" + _short_text(info["material"], 18)
            tk.Label(textbox, text=meta, bg=PANEL, fg=MUTED, font=(FONT, 8), anchor="w",
                     wraplength=330, justify="left").pack(fill="x", pady=(2, 0))

            buttons = tk.Frame(card, bg=PANEL)
            buttons.pack(fill="x", padx=8, pady=(0, 6))
            _btn(buttons, "资料/图标…", lambda it=item: self._open_item_dialog(it),
                 fg=GOLD_SOFT).pack(side="left")
            _btn(buttons, "长期换下", lambda it=item: self._clear_long((it.get("slots") or [None])[0]),
                 fg=ROSE).pack(side="right")
            _btn(buttons, "设为长期", lambda it=item: self._set_long(it), fg=GOLD).pack(
                side="right", padx=(0, 5))
            _btn(buttons, "临时脱下", lambda it=item: self._temp_off_item(it)).pack(
                side="right", padx=(0, 5))
            _btn(buttons, "临时穿上", lambda it=item: self._temp_on_item(it)).pack(
                side="right", padx=(0, 5))
        self._wardrobe_wrap.update_idletasks()
        self._on_wardrobe_configure()

    def _on_wardrobe_configure(self, _event=None):
        try:
            self._wardrobe_canvas.configure(scrollregion=self._wardrobe_canvas.bbox("all"))
        except (AttributeError, tk.TclError):
            pass

    def _on_wardrobe_canvas_configure(self, event):
        try:
            self._wardrobe_canvas.itemconfigure(self._wardrobe_window, width=event.width)
        except (AttributeError, tk.TclError):
            pass

    def _on_wardrobe_wheel(self, event):
        try:
            canvas = self._wardrobe_canvas
            px, py = self.winfo_pointerxy()
            inside = (canvas.winfo_rootx() <= px < canvas.winfo_rootx() + canvas.winfo_width()
                      and canvas.winfo_rooty() <= py < canvas.winfo_rooty() + canvas.winfo_height())
            if inside and getattr(event, "delta", 0):
                steps = -1 if event.delta > 0 else 1
                canvas.yview_scroll(steps * max(1, abs(int(event.delta)) // 120), "units")
                return "break"
        except (AttributeError, tk.TclError):
            pass

    def _refresh_temp(self):
        self._clear(self._temp_wrap)
        diff = self.clothing.temporary_diff()
        if not diff:
            tk.Label(self._temp_wrap, text="临时状态：与长期基准一致（没有临时穿脱）。",
                     bg=PANEL, fg=DIM, font=(FONT, 9), anchor="w").pack(fill="x")
            return
        for d in diff:
            row = tk.Frame(self._temp_wrap, bg=PANEL)
            row.pack(fill="x", pady=1)
            if d["state"] == "off":
                text = f"{d['label']}：{d['name']} 已脱下（{d['location']}）"
                color = ROSE
            else:
                text = f"{d['label']}：临时换成 {d['name']}"
                color = TEAL
            tk.Label(row, text=text, bg=PANEL, fg=color, anchor="w",
                     font=(FONT, 9)).pack(side="left")
            if d["state"] == "off":
                _btn(row, "临时穿上", lambda s=d["slot"]: self._temp_on(s), fg=TEAL).pack(side="right")
            else:
                _btn(row, "临时脱下", lambda s=d["slot"]: self._temp_off(s), fg=ROSE).pack(side="right")

    def _refresh_pending(self):
        self._clear(self._pending_wrap)
        items = self.clothing.pending_items()
        try:
            self._pending_clear_btn.configure(state="normal" if items else "disabled",
                                               fg=ROSE if items else DIM)
        except (AttributeError, tk.TclError):
            pass
        if not items:
            tk.Label(self._pending_wrap,
                     text="没有待获取的衣物。艾琳提到衣柜里没有的衣物时会记在这里；"
                          "收到实物后点「已拿到入柜」，不需要了点「移除」。",
                     bg=PANEL, fg=DIM, font=(FONT, 8), wraplength=470, justify="left",
                     anchor="w").pack(fill="x")
            return
        for pending in items[:4]:
            row = tk.Frame(self._pending_wrap, bg=PANEL)
            row.pack(fill="x", pady=1)
            tk.Label(row, text=f"{pending['label']} · {pending['item']}", bg=PANEL, fg=TEXT,
                     anchor="w", font=(FONT, 9), wraplength=250, justify="left").pack(side="left")
            _btn(row, "移除", lambda p=pending: self._remove_pending(p), fg=ROSE).pack(side="right")
            _btn(row, "已拿到入柜", lambda p=pending: self._obtain_pending(p),
                 fg=TEAL).pack(side="right", padx=(0, 6))
        if len(items) > 4:
            tk.Label(self._pending_wrap,
                     text=f"共 {len(items)} 条，这里先显示前 4 条；处理上面的条目后会自动显示下一条，"
                          "也可以点右上角「全部移除」。",
                     bg=PANEL, fg=GOLD_SOFT, font=(FONT, 8), wraplength=470, justify="left",
                     anchor="w").pack(fill="x")

    def _refresh_draft(self):
        self._clear(self._draft_wrap)
        self._draft_entries = {}
        rows = self.clothing.draft_rows()
        if not rows:
            tk.Label(self._draft_wrap, text="还没有草稿。点「从人物图识别」生成；识别不出的槽位会标成“未识别”，不会瞎写。",
                     bg=PANEL, fg=DIM, font=(FONT, 8), wraplength=470, justify="left",
                     anchor="w").pack(fill="x")
            return
        for row in rows:
            line = tk.Frame(self._draft_wrap, bg=PANEL)
            line.pack(fill="x", pady=1)
            tk.Label(line, text=row["label"], bg=PANEL, fg=MUTED, width=6, anchor="w",
                     font=(FONT, 9)).pack(side="left")
            var = tk.StringVar(value=row["item"])
            entry = tk.Entry(line, textvariable=var, bg=PANEL2, fg=TEXT, insertbackground=TEXT,
                             relief="flat", width=14, font=(FONT, 9))
            entry.pack(side="left", ipady=3)
            conf = CONF_LABEL.get(row["confidence"], row["confidence"] or "未识别")
            tk.Label(line, text=f"置信 {conf}", bg=PANEL, fg=DIM, font=(FONT, 8)).pack(side="left",
                                                                                      padx=(6, 0))
            self._draft_entries[row["slot"]] = var
        btns = tk.Frame(self._draft_wrap, bg=PANEL)
        btns.pack(fill="x", pady=(6, 0))
        _btn(btns, "确认写入长期基准", self._confirm_draft, accent=True).pack(side="left")
        _btn(btns, "丢弃草稿", self._drop_draft, fg=DIM).pack(side="left", padx=(8, 0))

    def _refresh_log(self):
        self._clear(self._log_wrap)
        logs = self.clothing.recent_log(6)
        if not logs:
            tk.Label(self._log_wrap, text="还没有衣物事件。", bg=PANEL, fg=DIM,
                     font=(FONT, 8)).pack(anchor="w")
            return
        for entry in logs:
            who = {"ai": "对话", "ui": "界面", "system": "系统"}.get(str(entry.get("source")), "?")
            color = ROSE if entry.get("result") == "rejected" else MUTED
            text = f"{str(entry.get('at', ''))[11:]} · {who} · {entry.get('note') or entry.get('action')}"
            tk.Label(self._log_wrap, text=text, bg=PANEL, fg=color, anchor="w",
                     font=(FONT, 8), wraplength=470, justify="left").pack(fill="x")

    def _status(self, text, color=MUTED):
        self._status_var.set(text)
        try:
            self._status_label.configure(fg=color)
        except (AttributeError, tk.TclError):
            pass

    # ------------------------------------------------------------------ 动作
    def _after_change(self, result, ok_color=TEAL):
        msg = str((result or {}).get("message") or "")
        self._status(msg, ok_color if (result or {}).get("ok") else ROSE)
        self.refresh()
        try:
            self.app.on_clothing_changed()
        except Exception:
            pass

    def _open_add_item(self):
        self._open_item_dialog(None)

    def _open_item_dialog(self, item=None):
        if self._item_dialog is not None:
            try:
                if self._item_dialog.winfo_exists():
                    self._item_dialog.lift()
                    self._item_dialog.focus_force()
                    return
            except tk.TclError:
                pass
            self._item_dialog = None
        self._item_dialog = ItemDialog(self, item)

    def _item_dialog_closed(self, dialog):
        if self._item_dialog is dialog:
            self._item_dialog = None

    def _choose_item(self, slot):
        items = self.clothing.items_for_slot(slot)
        if not items:
            messagebox.showinfo("衣柜里没有", f"{SLOT_NAMES[slot]}这个槽位还没有可换的衣物。",
                                parent=self)
            return
        menu = tk.Menu(self, tearoff=0, bg=PANEL2, fg=TEXT, activebackground=PANEL3,
                       activeforeground=GOLD, bd=0, font=(FONT, 9))
        for item in items:
            menu.add_command(label=f"{item['name']}",
                             command=lambda it=item: self._set_long(it, slot))
        try:
            menu.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            menu.grab_release()

    def _set_long(self, item, slot=None):
        slot = slot or (item.get("slots") or [None])[0]
        if slot is None:
            return
        self._after_change(self.clothing.set_baseline(
            slot, item.get("name") or item.get("id"), state=self.app.state))

    def _clear_long(self, slot):
        if slot is None:
            return
        self._after_change(self.clothing.clear_baseline(slot, state=self.app.state))

    def _temp_off(self, slot, location="手中"):
        self._after_change(self.clothing.temp_remove(slot, state=self.app.state, location=location))

    def _temp_on(self, slot):
        self._after_change(self.clothing.temp_wear(slot, state=self.app.state))

    def _temp_off_item(self, item):
        slot = (item.get("slots") or [None])[0]
        if slot:
            self._temp_off(slot)

    def _temp_on_item(self, item):
        slot = (item.get("slots") or [None])[0]
        if slot:
            self._after_change(self.clothing.temp_wear(slot, item.get("name"),
                                                       state=self.app.state))

    def _obtain_pending(self, pending):
        """已经拿到实物：只进衣柜，不自动改长期基准或临时穿戴。"""
        result = self.clothing.add_wardrobe_item(
            pending.get("item"), [pending.get("slot")], source="待获取入柜")
        self._after_change(result)
        return result

    def _remove_pending(self, pending):
        result = self.clothing.remove_pending(
            pending.get("slot"), pending.get("item"), source="ui")
        self._after_change(result)
        return result

    def _clear_all_pending(self):
        items = self.clothing.pending_items()
        if not items:
            self._refresh_pending()
            return {"ok": False, "status": "not_found", "message": "待获取清单已经是空的。"}
        confirmed = messagebox.askyesno(
            "全部移除待获取",
            f"要移除全部 {len(items)} 条待获取吗？\n这不会删衣柜里的衣物，也不会改当前穿戴。",
            parent=self)
        if not confirmed:
            return {"ok": False, "status": "cancelled", "message": "没有改动待获取清单。"}
        result = self.clothing.clear_pending(source="ui")
        self._after_change(result)
        return result

    def _reset_now(self):
        result = self.clothing.reset_now(state=self.app.state, reason="界面手动恢复")
        if not result.get("ok"):
            self._after_change(result)
            return result
        self._status("临时状态已清空，回到当前长期基准穿戴。", TEAL)
        self.refresh()
        try:
            self.app.on_clothing_changed()
        except Exception:
            pass
        return result

    def _purchase_placeholder(self):
        res = self.clothing.purchase_item("（未指定）")
        messagebox.showinfo("还没接入", res.get("message") or "not_implemented", parent=self)
        self._status("购买接口返回 not_implemented：不报价、不扣钱。", GOLD_SOFT)

    def _drop_draft(self):
        result = self.clothing.set_draft({}, source="丢弃")
        if result.get("ok"):
            self._status("草稿已丢弃。", DIM)
        else:
            self._status(str(result.get("message") or "草稿丢弃失败。"), ROSE)
        self.refresh()

    def _confirm_draft(self):
        rows = []
        for slot, var in self._draft_entries.items():
            rows.append({"slot": slot, "item": var.get().strip(), "confidence": "manual"})
        if not rows:
            self._status("没有可确认的草稿行。", ROSE)
            return
        res = self.clothing.confirm_draft(rows, state=self.app.state)
        self._after_change(res)

    def _recognize(self):
        if self._busy:
            return
        self._busy = True
        self._draft_btn.configure(state="disabled")
        self._status("正在用当前看图模型读艾琳人物图…（不写基准，只出草稿）", GOLD_SOFT)

        def worker():
            try:
                res = self.clothing.recognize_draft()
            except Exception as exc:                       # 兜底：不让异常打断窗口
                res = {"ok": False, "message": f"识别失败：{exc}"}
            try:
                self.after(0, lambda r=res: self._recognized(r))
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _recognized(self, res):
        self._busy = False
        try:
            self._draft_btn.configure(state="normal")
        except tk.TclError:
            pass
        self._status(str(res.get("message") or ""), TEAL if res.get("ok") else ROSE)
        self.refresh()

    # ------------------------------------------------------------------ 其它
    def close(self):
        self._stop_stage_anim()
        if self._item_dialog is not None:
            try:
                self._item_dialog.close()
            except (AttributeError, tk.TclError):
                pass
        try:
            self.app._clothing_win = None
        except Exception:
            pass
        self.destroy()


class ItemDialog(tk.Toplevel):
    """添加衣物，或编辑已有衣物的文字资料和图标。取消时不写任何内容。"""

    ICON_HINT = (
        "推荐：32×32 透明底 PNG，Q 版像素风的小衣服图标——主体居中、粗轮廓、色块少，"
        "缩到列表大小后仍能一眼认出。\n"
        "可以导入 PNG / JPG / WEBP / GIF / BMP（单张不超过 5MB，最长边不超过 2048px）；"
        "程序会自动等比缩小到 32×32，不用先把原图改成 32×32。动图只取第一帧。"
    )
    INFO_HINT = "只写外观、材质、体感和气味等文字；气味直接写进“说明”里。不要填写攻击、防御、价格、幸运之类的数值。留空也可以。"

    def __init__(self, owner, item=None):
        super().__init__(owner)
        self.owner = owner
        self.app = owner.app
        self.clothing = owner.clothing
        self._editing = item is not None
        self._item = copy.deepcopy(item) if item is not None else None
        self._icon_source = None
        self._clear_icon = False
        self._preview_photo = None
        self._closed = False
        self._slot_vars = {}
        self._info_vars = {}
        self._info_widgets = []

        self.title("艾琳的衣柜 · 编辑衣物" if self._editing else "艾琳的衣柜 · 添加衣物")
        self.configure(bg=BG)
        self.geometry(font_setup.geom(self, 820, 790))
        self.minsize(760, 700)
        self.transient(owner)
        self._status_var = tk.StringVar(value="保存后才会写入衣柜；点“取消”不会改动任何东西。")
        self._icon_status_var = tk.StringVar(value="")
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        self.bind("<Control-Return>", lambda _event: self._save())
        self._load_existing_preview()

    def _build(self):
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=16, pady=12)
        title = "编辑衣物" if self._editing else "添加衣物"
        tk.Label(outer, text=f"✦ {title}（方式 A：自己填写，不花金币）", bg=BG, fg=GOLD,
                 font=(FONT_T, 14, "bold"), anchor="w").pack(fill="x")
        tk.Label(outer, text="换装只记录外观、体感和文字资料，不涉及任何游戏数值。",
                 bg=BG, fg=MUTED, font=(FONT, 9), anchor="w").pack(fill="x", pady=(2, 8))

        card = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        card.pack(fill="both", expand=True)

        # ---- 基本信息
        tk.Label(card, text="① 名称和类型", bg=PANEL, fg=GOLD, font=(FONT_T, 10, "bold"),
                 anchor="w").pack(fill="x", padx=12, pady=(10, 4))
        form = tk.Frame(card, bg=PANEL)
        form.pack(fill="x", padx=12)
        name_var = tk.StringVar(value=(self._item or {}).get("name", ""))
        source_var = tk.StringVar(value=(self._item or {}).get("source", "手工加入"))
        self._name_var = name_var
        self._source_var = source_var
        for row, (label, var, hint) in enumerate([
            ("名称", name_var, "最多 24 字"),
            ("来源备注", source_var, "如：手工加入 / 商店购买 / 礼物"),
        ]):
            tk.Label(form, text=label, bg=PANEL, fg=MUTED, width=9, anchor="w",
                     font=(FONT, 9)).grid(row=row, column=0, sticky="w", pady=2)
            widget = _input_entry(form, var, width=46)
            widget.grid(row=row, column=1, sticky="w", ipady=3)
            self._info_widgets.append(widget)
            tk.Label(form, text=hint, bg=PANEL, fg=DIM, font=(FONT, 8)).grid(
                row=row, column=2, sticky="w", padx=(8, 0))
            if self._editing:
                widget.configure(state="readonly", readonlybackground=PANEL2)
                widget.configure(fg=MUTED)

        tk.Label(form, text="衣物类型（可多选）", bg=PANEL, fg=MUTED, anchor="w",
                 font=(FONT, 9)).grid(row=2, column=0, sticky="nw", pady=(6, 0))
        slots_frame = tk.Frame(form, bg=PANEL)
        slots_frame.grid(row=2, column=1, columnspan=2, sticky="w", pady=(4, 0))
        existing_slots = set((self._item or {}).get("slots") or [])
        for index, slot in enumerate(SLOT_ORDER):
            var = tk.BooleanVar(value=slot in existing_slots)
            self._slot_vars[slot] = var
            check = tk.Checkbutton(
                slots_frame, text=SLOT_NAMES[slot], variable=var, bg=PANEL, fg=TEXT,
                selectcolor=PANEL3, activebackground=PANEL, activeforeground=GOLD,
                highlightthickness=0, bd=0, font=(FONT, 9), padx=2, pady=1)
            check.grid(row=index // 5, column=index % 5, sticky="w", padx=(0, 10))
            if self._editing:
                check.configure(state="disabled", disabledforeground=MUTED)
        if self._editing:
            tk.Label(slots_frame, text="已有衣物的名称和类型只读；要换名字或类型可重新添加一件。",
                     bg=PANEL, fg=DIM, font=(FONT, 8)).grid(
                row=2, column=0, columnspan=5, sticky="w", pady=(3, 0))

        tk.Frame(card, bg=LINE, height=1).pack(fill="x", padx=12, pady=8)

        # ---- 图标
        tk.Label(card, text="② 图标（可选，列表里显示 32×32）", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(0, 3))
        icon_area = tk.Frame(card, bg=PANEL)
        icon_area.pack(fill="x", padx=12)
        self._preview_canvas = tk.Canvas(icon_area, width=96, height=96, bg=PANEL3,
                                         highlightthickness=1, highlightbackground=LINE, bd=0)
        self._preview_canvas.pack(side="left", padx=(0, 12))
        self._preview_canvas.create_text(48, 48, text="未选择图标", fill=DIM, font=(FONT, 8))
        icon_side = tk.Frame(icon_area, bg=PANEL)
        icon_side.pack(side="left", fill="x", expand=True)
        tk.Label(icon_side, text=self.ICON_HINT, bg=PANEL, fg=MUTED, font=(FONT, 8),
                 wraplength=570, justify="left", anchor="w").pack(fill="x")
        icon_buttons = tk.Frame(icon_side, bg=PANEL)
        icon_buttons.pack(fill="x", pady=(6, 0))
        _btn(icon_buttons, "选择图标…", self._pick_icon, fg=TEAL).pack(side="left")
        _btn(icon_buttons, "移除图标", self._remove_icon, fg=ROSE).pack(side="left", padx=(6, 0))
        tk.Label(icon_buttons, text="这里放大 3 倍预览，实际保存 32×32。", bg=PANEL, fg=DIM,
                 font=(FONT, 8)).pack(side="left", padx=(8, 0))
        tk.Label(icon_side, textvariable=self._icon_status_var, bg=PANEL, fg=GOLD_SOFT,
                 font=(FONT, 8), anchor="w", wraplength=570, justify="left").pack(
            fill="x", pady=(3, 0))

        tk.Frame(card, bg=LINE, height=1).pack(fill="x", padx=12, pady=8)

        # ---- 衣物资料
        tk.Label(card, text="③ 衣物资料（可选，纯文字）", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold"), anchor="w").pack(fill="x", padx=12, pady=(0, 2))
        tk.Label(card, text=self.INFO_HINT, bg=PANEL, fg=MUTED, font=(FONT, 8),
                 anchor="w", justify="left").pack(fill="x", padx=12)
        info = (self._item or {}).get("info") if isinstance((self._item or {}).get("info"), dict) else {}
        info_form = tk.Frame(card, bg=PANEL)
        info_form.pack(fill="x", padx=12, pady=(5, 0))
        for row, (key, label, hint) in enumerate([
            ("material", "材质", "如：米白亚麻、鞣软牛皮、旧棉布"),
            ("comfort", "舒适度", "如：柔软透气，久系略勒"),
        ]):
            var = tk.StringVar(value=str(info.get(key, "")))
            self._info_vars[key] = var
            tk.Label(info_form, text=label, bg=PANEL, fg=MUTED, width=9, anchor="w",
                     font=(FONT, 9)).grid(row=row, column=0, sticky="w", pady=2)
            entry = _input_entry(info_form, var, width=44)
            entry.grid(row=row, column=1, sticky="w", ipady=3)
            tk.Label(info_form, text=hint, bg=PANEL, fg=DIM, font=(FONT, 8)).grid(
                row=row, column=2, sticky="w", padx=(8, 0))
        tk.Label(info_form, text="说明", bg=PANEL, fg=MUTED, width=9, anchor="nw",
                 font=(FONT, 9)).grid(row=2, column=0, sticky="nw", pady=(4, 0))
        self._desc_text = tk.Text(info_form, height=4, width=62, wrap="word", bg=PANEL2,
                                  fg=TEXT, insertbackground=TEXT, relief="flat",
                                  highlightthickness=1, highlightbackground=LINE,
                                  highlightcolor=TEAL, font=(FONT, 9))
        self._desc_text.grid(row=2, column=1, columnspan=2, sticky="we", pady=(4, 0))
        self._desc_text.insert("1.0", str(info.get("description", "")))

        # ---- 底部
        footer = tk.Frame(outer, bg=BG)
        footer.pack(fill="x", pady=(8, 0))
        self._status_label = tk.Label(footer, textvariable=self._status_var, bg=BG, fg=MUTED,
                                      font=(FONT, 9), anchor="w", justify="left", wraplength=560)
        self._status_label.pack(side="left", fill="x", expand=True)
        _btn(footer, "保存到衣柜", self._save, accent=True).pack(side="right")
        _btn(footer, "取消", self.close).pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------------ 图标预览
    def _show_preview_bytes(self, data):
        self._preview_photo = None
        try:
            photo = tk.PhotoImage(data=base64.b64encode(data).decode("ascii")).zoom(3, 3)
        except (tk.TclError, ValueError):
            photo = None
        self._preview_canvas.delete("all")
        if photo is not None:
            self._preview_photo = photo
            self._preview_canvas.create_image(48, 48, image=photo)
        else:
            self._preview_canvas.create_text(48, 48, text="未选择图标", fill=DIM, font=(FONT, 8))

    def _load_existing_preview(self):
        if not self._editing:
            self._icon_status_var.set("没有选择图标也可以保存，列表里会显示“衣”字占位。")
            return
        icon_name = self._item.get("icon") if self._item else None
        try:
            icon_name = clothing_icons.normalize_icon_name(icon_name)
            path = clothing_icons.icon_path(icon_name, self.clothing.icon_dir) if icon_name else None
            if path is not None:
                self._show_preview_bytes(path.read_bytes())
                self._icon_status_var.set("当前图标；可选新图替换或移除。")
                return
        except (OSError, ValueError, tk.TclError):
            pass
        self._icon_status_var.set("当前没有图标；选择一张图即可添加。")

    def _pick_icon(self):
        try:
            source = filedialog.askopenfilename(
                parent=self, title="选择衣物图标",
                filetypes=[("图片文件", "*.png *.jpg *.jpeg *.webp *.gif *.bmp"),
                           ("所有文件", "*.*")])
        except tk.TclError:
            return
        if not source:
            return
        result = clothing_icons.prepare_icon(source, "preview", self.clothing.icon_dir)
        if not result.get("ok"):
            self._set_status(str(result.get("message") or "这张图不能用，请换一张。"), ROSE)
            return
        self._icon_source = source
        self._clear_icon = False
        self._show_preview_bytes(result["bytes"])
        self._icon_status_var.set("已选择新图标；点“保存到衣柜”后才写入。")
        self._set_status("图标预览正常，还没有保存。", TEAL)

    def _remove_icon(self):
        self._icon_source = None
        self._clear_icon = True
        self._preview_photo = None
        self._preview_canvas.delete("all")
        self._preview_canvas.create_text(48, 48, text="无图标", fill=DIM, font=(FONT, 8))
        self._icon_status_var.set("保存后会移除图标；直接关闭不会改动。")
        self._set_status("已标记移除图标，还没有保存。", GOLD_SOFT)

    # ------------------------------------------------------------------ 保存
    def _set_status(self, text, color=MUTED):
        self._status_var.set(str(text))
        try:
            self._status_label.configure(fg=color)
        except (AttributeError, tk.TclError):
            pass

    def _read_info(self):
        return {
            "material": self._info_vars["material"].get(),
            "comfort": self._info_vars["comfort"].get(),
            "description": self._desc_text.get("1.0", "end-1c"),
        }

    def _save(self):
        info = self._read_info()
        if self._editing:
            result = self.clothing.update_item_details(
                self._item.get("id"), info=info, icon_source=self._icon_source,
                clear_icon=self._clear_icon, source="ui")
        else:
            slots = [slot for slot in SLOT_ORDER if self._slot_vars[slot].get()]
            result = self.clothing.add_wardrobe_item(
                self._name_var.get(), slots, source=self._source_var.get().strip() or "手工加入",
                info=info, icon_source=self._icon_source)
        if not result.get("ok"):
            self._set_status(str(result.get("message") or "保存失败，请检查填写内容。"), ROSE)
            return result
        self.owner._after_change(result)
        self.close()
        return result

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._preview_photo = None
        try:
            self.owner._item_dialog_closed(self)
        finally:
            try:
                self.destroy()
            except tk.TclError:
                pass
