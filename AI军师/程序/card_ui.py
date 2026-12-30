# -*- coding: utf-8 -*-
"""卡片画布：插画铺满整张卡，字直接压在画上。

Tk 的 Label / Text 都是不透明白块，把画铺在它们后面会被压成一格格补丁；
所以这两张大卡的字改成 Canvas 图元，图片垫底、文字当图元画在上面。
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageEnhance, ImageTk
    _PIL_OK = True
except Exception:                      # 没 Pillow 就退成纯色底
    Image = None
    ImageDraw = None
    ImageTk = None
    _PIL_OK = False


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


class _Proxy:
    """让老的 .configure(text=…, fg=…) 调用照旧可用，改动落在画布上。"""

    def __init__(self, card, text="", fill=None):
        self.card = card
        self.text = text
        self.fill = fill

    def configure(self, **kw):
        if "text" in kw:
            self.text = kw["text"]
        if "fg" in kw or "foreground" in kw:
            self.fill = kw.get("fg", kw.get("foreground"))
        self.card.redraw()

    config = configure

    def cget(self, key):
        if key in ("text", "label"):
            return self.text
        if key in ("fg", "foreground"):
            return self.fill
        return ""


class _Bar:
    """属性条：标题 + 数值 + 分段像素条，画在卡片画布上。"""

    def __init__(self, card, title, color):
        self.card = card
        self.title = title
        self.color = color
        self.cur = 0
        self.max = 0

    def value(self):
        return f"{self.cur} / {self.max}" if self.max else ""

    def set(self, cur, maximum):
        self.cur = cur
        self.max = maximum
        self.card.redraw()


class _ToggleText:
    """画布上的可点文字（聊聊这段 / 全部 ▸）。"""

    def __init__(self, card, text, tag):
        self.card = card
        self.text = text
        self.tag = tag


class TextProxy:
    """把 StoryCard 的正文包装成原来 tk.Text 的用法（configure/delete/insert）。"""

    def __init__(self, card):
        self.card = card

    def configure(self, **kw):
        # state="normal"/"disabled" 之类的只读设置，照着 Tk 的行为忽略
        self.card.redraw()

    config = configure

    def delete(self, start, end=None):
        self.card.clear_body()

    def insert(self, index, text, tag=None):
        self.card.insert(index, text, tag)

    def see(self, *_a, **_k):
        pass


class BaseCard(tk.Canvas):
    """铺满插画的卡片底板：尺寸变了才重画底图，文字每次重排。"""

    FADE = 0.0          # 兼容旧参数，留空

    def __init__(self, parent, art, focus, C, scrim=(176, 108)):
        super().__init__(parent, bg=C["PANEL"], bd=0, highlightthickness=1,
                         highlightbackground=C["LINE"], highlightcolor=C["LINE"],
                         takefocus=0)
        self.C = C
        self._path = art
        self._focus = focus
        self._scrim = scrim
        self._bg_key = None
        self._bg_photo = None
        # 文字类卡片只保留原卡面，不叠加 ArtStrip 那种顶部压暗。
        # 子类需要顶部渐隐时会在自己的 __init__ 里覆盖这个值。
        self._keep_top = None
        self._job = None
        self._fontcache = {}
        self.bind("<Configure>", self._schedule)

    # ---------------------------------------------------------------- 基础
    def _fnt(self, spec):
        key = tuple(spec)
        f = self._fontcache.get(key)
        if f is None:
            try:
                f = tkfont.Font(root=self, font=spec)
            except Exception:
                f = None
            self._fontcache[key] = f
        return f

    def measure(self, text, spec):
        f = self._fnt(spec)
        if f is not None:
            try:
                return f.measure(text)
            except Exception:
                pass
        return len(text) * 11

    def lineheight(self, spec):
        f = self._fnt(spec)
        if f is not None:
            try:
                return f.metrics("linespace")
            except Exception:
                pass
        return int(spec[1] * 1.5)

    def clip(self, text, spec, width):
        """超宽就截断加省略号，别让字爬出卡片。"""
        text = text or ""
        if width <= 0 or self.measure(text, spec) <= width:
            return text
        out = text
        while out and self.measure(out + "…", spec) > width:
            out = out[:-1]
        return (out + "…") if out else ""

    def _schedule(self, _event=None):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(60, self.redraw)

    # ---------------------------------------------------------------- 底图
    def _bg(self, w, h):
        """整张卡铺图 + 压一层暗色（左重右轻），字才压得住。"""
        if not (_PIL_OK and self._path and Path(self._path).is_file()):
            return None
        if self._bg_key == (w, h):
            return self._bg_photo
        try:
            im = Image.open(self._path).convert("RGB")
            if im.width > 1200:
                im = im.resize((1200, max(1, int(im.height * 1200 / im.width))),
                               Image.LANCZOS)
            scale = max(w / float(im.width), h / float(im.height))
            im = im.resize((max(w, int(im.width * scale + 0.5)),
                            max(h, int(im.height * scale + 0.5))), Image.BILINEAR)
            fx, fy = self._focus
            ox = int(min(max(fx * im.width - w / 2.0, 0), im.width - w))
            oy = int(min(max(fy * im.height - h / 2.0, 0), im.height - h))
            if self._keep_top is not None:
                oy = int(min(max(self._keep_top * im.height - 4, 0),
                            max(0, im.height - h)))
            im = im.crop((ox, oy, ox + w, oy + h))
            im = ImageEnhance.Brightness(im).enhance(0.80)
            im = ImageEnhance.Color(im).enhance(0.88)
            # 蒙版在小图上算，再放大，省时间
            mw = 160
            mask = Image.new("L", (mw, 48), 0)
            px = mask.load()
            left, right = self._scrim
            for x in range(mw):
                fx_ = x / float(mw - 1)
                a = left - (left - right) * min(1.0, fx_ / 0.62)
                for y in range(48):
                    fy_ = y / 47.0
                    a2 = a + 34 * max(0.0, (fy_ - 0.58) / 0.42)
                    px[x, y] = max(0, min(255, int(a2)))
            mask = mask.resize((w, h), Image.BILINEAR)
            im = Image.composite(Image.new("RGB", (w, h), _rgb(self.C["BG"])), im, mask)
            fade = getattr(self, "_top_fade", 0)
            if fade:                       # 顶部渐隐，正文滚到边上不会一刀切断
                hh = min(h, 26)
                ramp = Image.new("L", (1, hh))
                rp = ramp.load()
                for yy in range(hh):
                    rp[0, yy] = int(fade * (1 - yy / float(hh)))
                im.paste(Image.new("RGB", (w, hh), _rgb(self.C["BG"])), (0, 0),
                         ramp.resize((w, hh)))
            self._bg_photo = ImageTk.PhotoImage(im)
            self._bg_key = (w, h)
        except Exception:
            self._bg_photo = None
            self._bg_key = (w, h)
        return self._bg_photo

    def _paint_bg(self, w, h):
        self.delete("all")
        photo = self._bg(w, h)
        if photo is not None:
            self.create_image(0, 0, anchor="nw", image=photo, tags="bg")

    # ---------------------------------------------------------------- 小装饰
    def _dotted(self, x0, y, x1, dim=None):
        """标题下那条点阵细线，跟卡片原来的像素风格接上。"""
        C = self.C
        bright = C.get("PX_GOLD", "#c9a86c")
        dim = dim or C.get("PX_DIM", "#2f4a45")
        x = x0
        i = 0
        while x < x1 - 3:
            self.create_rectangle(x, y, x + 3, y + 2,
                                  fill=bright if i % 4 == 0 else dim, outline="")
            x += 6
            i += 1

    def _segbar(self, x0, y, w, ratio, color):
        """底色一条细底线，已填充的部分画成一格一格的像素块。"""
        C = self.C
        cell, gap, h = 5, 2, 7
        self.create_rectangle(x0, y + h - 2, x0 + w, y + h,
                              fill=C["BAR_EMPTY"], outline="")
        n = max(1, int((w + gap) // (cell + gap)))
        filled = int(round(n * max(0.0, min(1.0, ratio))))
        for i in range(min(filled, n)):
            cx = x0 + i * (cell + gap)
            if cx + cell > x0 + w:
                break
            self.create_rectangle(cx, y, cx + cell, y + h,
                                  fill=color, outline="")


class StateCard(BaseCard):
    """实时状态：森林古道上回头招手的艾琳垫底，字压在全幅画上。"""

    PAD = 14

    def __init__(self, parent, art, focus, C):
        super().__init__(parent, art, focus, C, scrim=(186, 104))
        self.note = _Proxy(self, "等待游戏启动…", C["DIM"])
        self.loc = _Proxy(self, "等待旅人入梦…", C["TEXT"])
        self.sub = _Proxy(self, "", C["MUTED"])
        self.turn = _Proxy(self, "回合 —", C["GOLD"])
        self.date = _Proxy(self, "等待读取日期", C["MUTED"])
        self.meta = _Proxy(self, "", C["MUTED"])
        self.bars = [_Bar(self, "生命 HP", C["ROSE"]),
                     _Bar(self, "魔力 MP", C["BLUE"]),
                     _Bar(self, "体力 SP", C["GREEN"])]
        self.inv = None
        self.on_more = None
        self._hits = []
        self._hover = None
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<Button-1>", self._on_click)

    # ---------------------------------------------------------------- 数据
    def set_inventory(self, data):
        self.inv = data
        self.redraw()

    # ---------------------------------------------------------------- 交互
    def _chip_at(self, x, y):
        for x0, y0, x1, y1, key in self._hits:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return key
        return None

    def _set_hover(self, key):
        if key != self._hover:
            self._hover = key
            self.redraw()

    def _on_motion(self, event):
        key = self._chip_at(event.x, event.y)
        self._set_hover(key)
        self.configure(cursor="hand2" if key == "more" else "arrow")

    def _on_click(self, event):
        if self._chip_at(event.x, event.y) == "more" and callable(self.on_more):
            self.on_more()

    # ---------------------------------------------------------------- 绘制
    def redraw(self, _event=None):
        try:
            W, H = self.winfo_width(), self.winfo_height()
        except tk.TclError:
            return
        if W <= 2 or H <= 2:
            return
        self._hits = []
        self._paint_bg(W, H)
        C = self.C
        F, FT = C["FONT"], C["FONT_T"]
        pad = self.PAD
        y = 11
        self.create_text(pad, y, anchor="nw", text="◆ 实时状态",
                         fill=C["GOLD"], font=(FT, 9, "bold"))
        self.create_text(W - pad, y + 1, anchor="ne",
                         text=self.clip(self.note.text, (F, 8), W - 2 * pad - 130),
                         fill=self.note.fill or C["DIM"], font=(F, 8))
        y += 20
        self._dotted(pad, y, W - pad)
        y += 12

        loc_font = (FT, 15, "bold")
        self.create_text(pad, y, anchor="nw", text=self.loc.text,
                         fill=C["TEXT"], font=loc_font)
        lw = self.measure(self.loc.text, loc_font)
        lh = self.lineheight(loc_font)
        if self.sub.text:
            self.create_text(pad + lw + 10, y + lh - 4, anchor="sw",
                             text=self.sub.text, fill=C["MUTED"], font=(F, 8))
        self.create_text(W - pad, y - 2, anchor="ne", text=self.turn.text,
                         fill=C["GOLD"], font=(FT, 12, "bold"))
        self.create_text(W - pad, y + 22, anchor="ne", text=self.date.text,
                         fill=C["MUTED"], font=(F, 8))
        y += max(lh, 38) + 6

        gap = 26
        colw = (W - 2 * pad - 2 * gap) / 3.0
        for i, bar in enumerate(self.bars):
            x0 = pad + i * (colw + gap)
            self.create_text(x0, y, anchor="nw", text=bar.title,
                             fill=C["MUTED"], font=(F, 8))
            self.create_text(x0 + colw, y, anchor="ne", text=bar.value(),
                             fill=C["TEXT"], font=(FT, 8, "bold"))
            ratio = (bar.cur / float(bar.max)) if bar.max else 0.0
            self._segbar(x0, y + 15, colw, ratio, bar.color)
        y += 15 + 7 + 10

        if self.meta.text:
            self.create_text(pad, y, anchor="nw",
                             text=self.clip(self.meta.text, (F, 8), W - 2 * pad),
                             fill=C["MUTED"], font=(F, 8))
            y += 17
        self._content_bottom = y + 3 + 21
        self._draw_inventory(pad, y + 3, W - pad, H)

    def _chip(self, x, y, text, fill, fg, tag=None, pad=6, h=17):
        w = self.measure(text, (self.C["FONT"], 8)) + pad * 2
        lit = tag is not None and self._hover == tag
        self.create_rectangle(x, y, x + w, y + h,
                              fill=self.C["PANEL3"] if lit else fill, outline="")
        self.create_text(x + pad, y + h / 2, anchor="w", text=text, fill=fg,
                         font=(self.C["FONT"], 8))
        if tag:
            self._hits.append((x, y, x + w, y + h, tag))
        return x + w + 4

    def _draw_inventory(self, x0, y, x1, H):
        C = self.C
        F, FT = C["FONT"], C["FONT_T"]
        inv = self.inv
        if inv is None:
            return
        if inv.get("hint"):
            self.create_text(x0, y, anchor="nw", text=inv["hint"],
                             fill=inv.get("hint_fg") or C["DIM"], font=(F, 8))
            return
        if inv.get("lines"):
            for i, line in enumerate(inv["lines"][:2]):
                self.create_text(x0, y + i * 16, anchor="nw", text=line,
                                 fill=C["TEAL"], font=(F, 8))
            return
        row = y
        # 卡被拖矮时先扔掉「装备」行，装备件数并到行囊行里，别让字被卡片下沿切掉。
        avail = H - y - 3
        show_equip = bool(inv.get("equip")) and avail >= 42
        if show_equip:
            x = x0 + self.measure("装备", (FT, 8, "bold")) + 8
            self.create_text(x0, row + 8, anchor="w", text="装备",
                             fill=C["MUTED"], font=(FT, 8, "bold"))
            shown = 0
            for label in inv["equip"]:
                if x + self.measure(label, (F, 8)) + 14 > x1 - 44:
                    break       # 别越过卡片右边界
                x = self._chip(x, row, label, C["PANEL2"], C["GOLD_SOFT"])
                shown += 1
            left = inv.get("equip_extra", 0) + len(inv["equip"]) - shown
            if left:
                self.create_text(x, row + 8, anchor="w", text=f"＋{left}件",
                                 fill=C["DIM"], font=(F, 8))
            row += 21
        elif inv.get("equip"):
            row = y
        if row + 18 <= H - 1 or not inv.get("equip"):
            bag_head = f"行囊 {inv.get('total', 0)} 格"
            if inv.get("equip") and not show_equip:
                bag_head += f" · 装备 {len(inv['equip'])} 件"
            x = x0 + self.measure(bag_head, (FT, 8, "bold")) + 8
            self.create_text(x0, row + 8, anchor="w", text=bag_head,
                             fill=C["MUTED"], font=(FT, 8, "bold"))
            more_w = self.measure("全部 ▸", (F, 8)) + 8
            for label in inv.get("bag", []):
                if x + self.measure(label, (F, 8)) + 12 > x1 - more_w:
                    break
                x = self._chip(x, row, label, C["PANEL2"], C["TEAL"])
            if inv.get("bag_extra"):
                self.create_text(x, row + 8, anchor="w",
                                 text=f"＋{inv['bag_extra']}种",
                                 fill=C["DIM"], font=(F, 8))
            self._chip(x1 - more_w - 2, row, "全部 ▸", C["PANEL"], C["GOLD_SOFT"],
                       tag="more", pad=4)


class StoryCard(BaseCard):
    """正在读到的故事：夜里旅馆读书的艾琳垫底，故事正文压在全幅画上。"""

    PAD = 15

    def __init__(self, parent, art, focus, C, on_ask=None):
        super().__init__(parent, art, focus, C, scrim=(196, 96))
        self.meta = _Proxy(self, "等待剧情出现", C["DIM"])
        self.body = ""
        self.placeholder = False
        self.on_ask = on_ask
        self._hover_btn = False
        self._ask_item = None
        self.tag_bind("ask", "<Enter>", lambda _e: self._hover(True))
        self.tag_bind("ask", "<Leave>", lambda _e: self._hover(False))
        self.tag_bind("ask", "<Button-1>", lambda _e: self._ask())

    def _hover(self, on):
        """只改这一件字元的颜色。重画会重建图元，触发新的 Enter/Leave 死循环。"""
        if on == self._hover_btn:
            return
        self._hover_btn = on
        if self._ask_item is not None:
            try:
                self.itemconfigure(self._ask_item, fill=self.C["GOLD"] if on else self.C["TEAL"])
            except tk.TclError:
                self._ask_item = None

    def _ask(self):
        if callable(self.on_ask):
            self.on_ask()

    # 兼容原来 tk.Text 的三件套
    def configure_body(self, **kw):
        pass

    def insert(self, _index, text, tag=None):
        self.body += text
        self.placeholder = (tag == "placeholder")
        self.redraw()

    def clear_body(self):
        self.body = ""
        self.placeholder = False

    def set_state(self, _s):
        pass

    def redraw(self, _event=None):
        try:
            W, H = self.winfo_width(), self.winfo_height()
        except tk.TclError:
            return
        if W <= 2 or H <= 2:
            return
        self._paint_bg(W, H)
        C = self.C
        F, FT = C["FONT"], C["FONT_T"]
        pad = self.PAD
        title_font = (FT, 10, "bold")
        y = 12
        self.create_text(pad, y, anchor="nw", text="✦ 正在读到的故事",
                         fill=C["GOLD"], font=title_font)
        tw = self.measure("✦ 正在读到的故事", title_font)
        ax = pad + tw + 14
        self._ask_item = self.create_text(ax, y + 1, anchor="nw", text="聊聊这段",
                                          fill=C["GOLD"] if self._hover_btn else C["TEAL"],
                                          font=(F, 8), tags="ask")
        aw = self.measure("聊聊这段", (F, 8))
        # 状态文字跟着标题往左排，不压在右边的插画上
        meta_txt = "· " + (self.meta.text or "")
        room = int((W - 2 * pad) * 0.66) - (ax + aw + 12 - pad)
        if room > 30:
            self.create_text(ax + aw + 12, y + 1, anchor="nw",
                             text=self.clip(meta_txt, (F, 8), room),
                             fill=self.meta.fill or C["DIM"], font=(F, 8))
        y += 22
        # 点阵线只铺到文字列，别横穿右边艾琳的脸
        self._dotted(pad, y, pad + int((W - 2 * pad) * 0.66))
        y += 11

        if not self.body:
            return
        size = 9 if self.placeholder else 10
        font = (F, size)
        lh = self.lineheight(font)
        room = H - y - 10
        max_lines = max(1, int(room // lh))
        lines = self._wrap(self.body, font, int((W - 2 * pad) * 0.66))
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1][:max(1, len(lines[-1]) - 1)] + "…"
        self.create_text(pad, y, anchor="nw", text="\n".join(lines),
                         fill=C["DIM"] if self.placeholder else C["TEXT"],
                         font=font)

    def _wrap(self, text, font, width):
        out = []
        for para in (text or "").split("\n"):
            para = para.rstrip()
            if not para:
                out.append("")
                continue
            cur = ""
            for ch in para:
                if self.measure(cur + ch, font) <= width:
                    cur += ch
                else:
                    out.append(cur)
                    cur = ch
            out.append(cur)
        return out


class ChatCanvas(BaseCard):
    """对话区：插画铺满，聊天正文用画布图元压在上面。

    tk.Text 是不透明白块，铺图会被压成一块补丁，所以这里自己排字：
    逐段 append 的写法跟原来的 Text 一致（insert/see/delete/state），
    只是为了不卡，只在追加时增量画新的那几行，改尺寸才整段重排。
    """

    PAD_X = 13
    PAD_Y = 10
    BODY = 1.0           # 文字列占卡片宽的比例：铺满整张卡（右侧不再切给人像）
    _top_fade = 150      # 顶部渐隐
    _shadow = True       # 正文压一层 1px 暗影，字压在人物亮面上也不糊

    def __init__(self, parent, art, focus, C):
        super().__init__(parent, art, focus, C, scrim=(206, 124))
        self.tags = {}
        self._runs = []
        self._ready = False
        self._at_bottom = True
        self._user_yscroll = None
        self._locked = False
        self._base_lh = 24
        self._reset_line()
        try:
            tk.Canvas.configure(self, yscrollcommand=self._yscroll, takefocus=0)
        except Exception:
            pass
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Button-4>", lambda _e: self._scroll_by(-2))
        self.bind("<Button-5>", lambda _e: self._scroll_by(2))
        self.bind("<Button-3>", self._popup_copy)

    # ------------------------------------------------------------ 兼容 Text
    def configure(self, **kw):
        state = kw.pop("state", None)
        if state is not None:
            self._locked = (state == "disabled")
        if "yscrollcommand" in kw:
            self._user_yscroll = kw.pop("yscrollcommand")
        if kw:
            super().configure(**kw)

    config = configure

    def tag_configure(self, name, **kw):
        conf = self.tags.setdefault(name, {})
        for k, v in kw.items():
            if k in ("foreground", "fg"):
                conf["fg"] = v
            elif k in ("font", "f"):
                conf["font"] = v
            elif k in ("spacing1", "sp1"):
                conf["sp1"] = int(v)
            elif k in ("spacing3", "sp3"):
                conf["sp3"] = int(v)
            elif k in ("lmargin1", "lmargin2", "lm"):
                conf["lm"] = int(v)
            elif k in ("rmargin", "rm"):
                conf["rm"] = int(v)
            elif k == "justify":
                conf["justify"] = v

    def insert(self, _index, text, tag=None):
        tags = tag if isinstance(tag, tuple) else ((tag,) if tag else ())
        self._runs.append((text, tuple(tags)))
        was_bottom = self._view_at_bottom()
        if self._ready:
            self._emit(text, tuple(tags))
            self._finish(force_bottom=was_bottom)
        else:
            self.redraw()

    def _view_at_bottom(self):
        try:
            _first, last = self.yview()
            return last >= 0.995
        except Exception:
            return True

    def see(self, *_a):
        self._at_bottom = True
        try:
            self.yview_moveto(1.0)
            self._glue_bg()
        except Exception:
            pass

    def get(self, index1="1.0", index2=None):
        """只读兼容旧测试/维护脚本的整段读取（"1.0" 到 "end"）。"""
        start = str(index1).strip()
        stop = "end" if index2 is None else str(index2).strip()
        if start in ("1.0", "1") and stop == "end":
            return "".join(text for text, _tags in self._runs)
        return ""

    def delete(self, *args):
        # 只有 tk.Text 那种 delete("1.0", "end") 才算清空，别的（"all"/标签名）照常删图元
        if args and isinstance(args[0], str) and args[0].strip().startswith("1."):
            self._runs.clear()
            tk.Canvas.delete(self, "all")
            self._ready = False
            self.redraw()
            return
        return tk.Canvas.delete(self, *args)

    # 滚动
    def _yscroll(self, first, last):
        try:
            self._at_bottom = float(last) >= 0.995
        except (TypeError, ValueError):
            pass
        self._glue_bg()
        if self._user_yscroll is not None:
            self._user_yscroll(first, last)

    def _glue_bg(self):
        """底图和顶部渐隐固定在视口上，别跟着正文一起滚走。"""
        try:
            top = self.canvasy(0)
        except tk.TclError:
            return
        for item in (getattr(self, "_bg_item", None), getattr(self, "_fade_item", None)):
            if item is None:
                continue
            try:
                self.coords(item, 0, top)
            except tk.TclError:
                pass
        fade = getattr(self, "_fade_item", None)
        if fade is not None:
            try:
                self.tag_raise(fade)      # 盖在正文上，滚到顶的文字才会自然淡出
            except tk.TclError:
                pass

    def _build_fade(self, w):
        from PIL import Image as _Im
        hh = 30
        im = _Im.new("RGBA", (w, hh), (0, 0, 0, 0))
        px = im.load()
        r, g, b = _rgb(self.C["BG"])
        for y in range(hh):
            a = int(240 * (1 - y / float(hh)) ** 1.6)
            for x in range(w):
                px[x, y] = (r, g, b, a)
        return ImageTk.PhotoImage(im)

    def _paint_bg(self, w, h):
        tk.Canvas.delete(self, "all")
        self._bg_item = None
        self._fade_item = None
        photo = self._bg(w, h)
        if photo is not None:
            self._bg_item = self.create_image(0, 0, anchor="nw", image=photo, tags="bg")
        if getattr(self, "_fade_key", None) != w:
            try:
                self._fade_photo = self._build_fade(w)
                self._fade_key = w
            except Exception:
                self._fade_photo = None
        if getattr(self, "_fade_photo", None) is not None:
            self._fade_item = self.create_image(0, 0, anchor="nw",
                                                image=self._fade_photo, tags="fade")

    def _scroll_by(self, units):
        self.yview_scroll(units, "units")
        self._glue_bg()
        try:
            _first, last = self.yview()
            self._at_bottom = last >= 0.995
        except Exception:
            pass

    def _wheel(self, event):
        self._scroll_by(-1 if event.delta > 0 else 1)
        return "break"

    def _popup_copy(self, event):
        try:
            text = "".join(t for t, _tags in self._runs)
            self.clipboard_clear()
            self.clipboard_append(text)
            self.create_text(event.x, event.y - 12, text="已复制整段对话",
                             fill=self.C["GOLD"], font=(self.C["FONT"], 8),
                             anchor="w", tags="toast")
            self.after(900, lambda: self.delete("toast"))
        except Exception:
            pass

    # ------------------------------------------------------------ 排版
    def _reset_line(self):
        self._cx = self.PAD_X
        self._y = self.PAD_Y
        self._line_items = []
        self._line_h = 0
        self._line_sp3 = 0
        self._line_w = 0
        self._center = False

    def redraw(self, _event=None):
        try:
            W, H = self.winfo_width(), self.winfo_height()
        except tk.TclError:
            return
        if W <= 2 or H <= 2:
            return
        was_bottom = self._view_at_bottom()
        self._paint_bg(W, H)
        self._colw = max(120, int((W - 2 * self.PAD_X) * self.BODY))
        self._base_lh = self.lineheight((self.C["FONT"], 10))
        self._reset_line()
        self._ready = True
        for text, tags in self._runs:
            self._emit(text, tags)
        self._end_line()
        self._finish(W, force_bottom=was_bottom)

    def _finish(self, W=None, force_bottom=False):
        try:
            W = W or self.winfo_width()
            self.configure(scrollregion=(0, 0, W, max(self._y + 6, self.winfo_height())))
            if force_bottom:
                self._at_bottom = True
                self.yview_moveto(1.0)
            self._glue_bg()
        except tk.TclError:
            pass

    def _emit(self, text, tags):
        conf = {}
        for name in tags:
            conf.update(self.tags.get(name) or {})
        fg = conf.get("fg") or self.C["TEXT"]
        font = conf.get("font") or (self.C["FONT"], 10)
        lh = self.lineheight(font)
        lm = conf.get("lm", 0)
        rm = conf.get("rm", 0)
        sp1 = conf.get("sp1", 0)
        sp3 = conf.get("sp3", 0)
        center = conf.get("justify") == "center"
        first = True
        for part in (text or "").split("\n"):
            if not first:
                self._end_line()
            first = False
            if part:
                if not self._line_items and sp1:
                    self._y += sp1
                if center:
                    self._center = True
                self._draw_part(part, fg, font, lh, lm, rm)
            self._line_h = max(self._line_h, lh)
            self._line_sp3 = max(self._line_sp3, sp3)

    def _draw_part(self, part, fg, font, lh, lm, rm):
        limit = self.PAD_X + self._colw - rm
        start = self.PAD_X + lm
        if not self._line_items:
            self._cx = start
        i = 0
        n = len(part)
        while i < n:
            avail = limit - self._cx
            if avail < 10:
                self._end_line()
                self._cx = start
                avail = limit - self._cx
            chunk = ""
            w = 0.0
            while i < n:
                ch = part[i]
                cw = self.measure(ch, font)
                if chunk and w + cw > avail:
                    break
                chunk += ch
                w += cw
                i += 1
                if w >= avail:
                    break
            # 别让「，。」这类收尾标点单独掉到下一行
            while i < n and part[i] in "，。、；：！？）》」』”’":
                cw2 = self.measure(part[i], font)
                chunk += part[i]
                w += cw2
                i += 1
                if w >= avail + 26:
                    break
            self._place(chunk, fg, font, lh, self._cx, w)
            self._cx += w
            if i < n:
                self._end_line()
                self._cx = start

    def _place(self, text, fg, font, lh, x, w):
        dy = max(0, (self._base_lh - lh) // 2)
        if self._shadow:                  # 先垫一层暗影，压在人物亮面上也读得清
            sh = self.create_text(x + 1, self._y + dy + 1, anchor="nw", text=text,
                                  fill=self.C["BG"], font=font)
            self._line_items.append(sh)
        item = self.create_text(x, self._y + dy, anchor="nw", text=text,
                                fill=fg, font=font)
        self._line_items.append(item)
        self._line_h = max(self._line_h, lh)
        self._line_w += w

    def _end_line(self):
        if self._line_items:
            if self._center and self._line_w:
                off = max(0, int((self._colw - self._line_w) // 2))
                if off:
                    for item in self._line_items:
                        self.move(item, off, 0)
            self._y += self._line_h + self._line_sp3
        else:
            self._y += 5                  # 空行（段间 gap）
        self._line_items = []
        self._line_h = 0
        self._line_sp3 = 0
        self._line_w = 0
        self._center = False
        self._cx = self.PAD_X


class ArtStrip(tk.Canvas):
    """一条横向像素绘本：铺满一块区域，底部可以压成一块纯色「路面」，
    好让输入框直接坐在画上，而不是另外接一个空框。
    """

    def __init__(self, parent, art, C, h=34, focus=(0.5, 0.62), dim=0.92,
                 scrim=None, keep_top=None):
        super().__init__(parent, bg=C["PANEL"], bd=0, highlightthickness=0,
                         height=h, takefocus=0)
        self.C = C
        self._path = art
        self._focus = focus
        self._dim = dim
        self._scrim = scrim            # (底下多少像素, 颜色)
        self._keep_top = keep_top      # 给定原图上的纵向位置，宽窗裁切时优先保住它
        self._key = None
        self._photo = None
        self._item = None
        self._job = None
        self.bind("<Configure>", self._on_conf)

    def _on_conf(self, _event=None):
        if self._job:
            try:
                self.after_cancel(self._job)
            except Exception:
                pass
        self._job = self.after(60, self.redraw)

    def _build(self, w, h):
        if not (_PIL_OK and self._path and Path(self._path).is_file()):
            return None
        if self._key == (w, h):
            return self._photo
        try:
            im = Image.open(self._path).convert("RGB")
            scale = max(w / float(im.width), h / float(im.height))
            im = im.resize((max(w, int(im.width * scale + 0.5)),
                            max(h, int(im.height * scale + 0.5))), Image.LANCZOS)
            fx, fy = self._focus
            sh = im.height
            ox = int(min(max(fx * im.width - w / 2.0, 0), im.width - w))
            oy = int(min(max(fy * im.height - h / 2.0, 0), im.height - h))
            if self._keep_top is not None:
                oy = int(min(max(self._keep_top * im.height - 4, 0),
                            max(0, im.height - h)))
            im = im.crop((ox, oy, ox + w, oy + h))
            im = ImageEnhance.Brightness(im).enhance(self._dim)
            # 左右两端压暗，像从暗处透出来
            edge = max(20, w // 16)
            ramp = Image.new("L", (edge, 1))
            rp = ramp.load()
            for x in range(edge):
                rp[x, 0] = int(78 * (1 - x / float(edge)) ** 1.5)
            ramp = ramp.resize((edge, h), Image.BILINEAR)
            dark = Image.new("RGB", (edge, h), _rgb(self.C["PANEL"]))
            im.paste(dark, (0, 0), ramp)
            im.paste(dark.transpose(Image.FLIP_LEFT_RIGHT),
                     (w - edge, 0), ramp.transpose(Image.FLIP_LEFT_RIGHT))
            # 顶端一点渐隐：只有把画裁掉一截时才盖，否则会把人物脑袋糊掉
            crop = max(0, sh - h)
            th = 0 if (crop < 10 or self._keep_top is not None) else max(6, min(16, crop))
            if th:
                top = Image.new("L", (1, th))
                tp = top.load()
                for y in range(th):
                    tp[0, y] = int(210 * (1 - y / float(th)) ** 1.5)
                im.paste(Image.new("RGB", (w, th), _rgb(self.C["PANEL"])), (0, 0),
                         top.resize((w, th), Image.BILINEAR))
            # 底部压成一块纯色路面：输入行就坐在这块纯色上，看不出接缝
            if self._scrim:
                band, col = self._scrim
                band = max(0, min(int(band), h - 6))
                if band:
                    g = min(12, max(4, band // 2))
                    mask = Image.new("L", (1, band), 255)
                    mp = mask.load()
                    for y in range(min(g, band)):
                        mp[0, y] = int(255 * (y / float(g)) ** 1.3)
                    mask = mask.resize((w, band), Image.BILINEAR)
                    im.paste(Image.new("RGB", (w, band), _rgb(col)),
                             (0, h - band), mask)
            self._photo = ImageTk.PhotoImage(im)
            self._key = (w, h)
            return self._photo
        except Exception:
            return None

    def redraw(self, _event=None):
        try:
            w, h = self.winfo_width(), self.winfo_height()
        except tk.TclError:
            return
        if w <= 2 or h <= 2:
            return
        photo = self._build(w, h)
        if photo is None:
            return
        if self._item is None:
            self._item = self.create_image(0, 0, anchor="nw", image=photo)
        else:
            self.itemconfigure(self._item, image=photo)
        self.tag_lower(self._item)


class PixelMenu(tk.Toplevel):
    """军师风格的弹出菜单，替换默认的 tk.Menu。

    默认 tk.Menu 只是一块纯色，看着太素：这里整块用一张压暗的插画当底
    （默认「卡面_故事」的夜里旅馆），四角贴像素括号、抬头配小艾琳头像、
    抬头下面排点阵分栏线、鼠标划过的条目压一条金色游标。

    接口照 tk.Menu 写（add_command / add_separator / tk_popup / grab_release），
    调用处基本不用改。
    """

    PAD = 10
    ITEM_H = 25
    SEP_H = 10
    HEAD_H = 32

    def __init__(self, parent, C, art=None, title="艾琳 · 军师", mascot=None,
                 watermark=None, **kw):
        super().__init__(parent)
        self.withdraw()
        self.overrideredirect(True)
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.C = C
        self._art = Path(art) if art else None
        self._mascot = Path(mascot) if mascot else None
        self._wm = Path(watermark) if watermark else None
        self._title = title
        self._items = []
        self._rows = []
        self._by_idx = {}
        self._hover = -1
        self._built = False
        self._mw = self._mh = 0
        self._photos = {}
        self._active = False
        self._dismiss_job = None
        self._dismiss_armed = False
        self._trigger = None
        self._on_close = None
        self.canvas = tk.Canvas(self, bg=C["PANEL2"], highlightthickness=0,
                                bd=0, takefocus=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Button-1>", self._on_click)
        self.bind("<Escape>", self._on_escape_key)
        self.bind("<Up>", lambda _e: self._move_hover(-1))
        self.bind("<Down>", lambda _e: self._move_hover(1))
        self.bind("<Home>", lambda _e: self._move_hover(0, absolute=0))
        self.bind("<End>", lambda _e: self._move_hover(0, absolute=-1))
        self.bind("<Return>", self._on_accept_key)
        self.bind("<space>", self._on_accept_key)
        self.bind("<FocusOut>", self._on_focus_out, add="+")

    # ------------------------------------------------------------ tk.Menu 兼容
    def set_trigger(self, widget):
        """记下打开本菜单的按钮；按 Esc/键盘确认后把焦点还给它是调用方的事。"""
        self._trigger = widget
        return self

    def set_on_close(self, callback):
        """无论点选、Esc 还是点外面收起，都通知调用方清掉触发按钮的打开态。"""
        self._on_close = callback
        return self

    def add_command(self, label="", command=None, state="normal", **kw):
        self._items.append({
            "kind": "item", "label": str(label), "command": command,
            "enabled": state != "disabled",
            "color": kw.get("foreground") or kw.get("fg"),
            "icon": kw.get("icon"),
        })
        self._built = False
        return self

    def add_separator(self, **kw):
        self._items.append({"kind": "sep"})
        self._built = False
        return self

    def add(self, label, command=None, enabled=True):
        return self.add_command(label, command, "normal" if enabled else "disabled")

    def separator(self):
        return self.add_separator()

    def grab_release(self):
        pass                     # tk.Menu 留下的接口，这里不需要

    config = tk.Toplevel.configure

    # ------------------------------------------------------------ 画
    def _font(self):
        return tkfont.Font(family=self.C["FONT"], size=9)

    def _bg_photo(self, w, h):
        if not _PIL_OK:
            return None
        key = ("bg", w, h)
        if key in self._photos:
            return self._photos[key]
        C = self.C
        try:
            # 1) 底：自上而下的深林绿渐变
            top, bot = _rgb(C["PANEL2"]), _rgb(C["BG"])
            im = Image.new("RGB", (w, h))
            d = ImageDraw.Draw(im)
            for y in range(h):
                t = y / float(max(1, h - 1))
                d.line([(0, y), (w, y)],
                       fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bot)))
            # 2) 右下角压一只像素艾琳当水印，淡到只当纹理
            wm = self._watermark_photo(w, h)
            if wm is not None:
                im = im.convert("RGBA")
                im.alpha_composite(wm)
                im = im.convert("RGB")
            # 3) 4px 点阵：隔行隔列点一下，做像素织理，不画成格子布
            d = ImageDraw.Draw(im)
            dot = (36, 48, 45)
            for y in range(3, h, 4):
                for x in range(3, w, 4):
                    d.point((x, y), fill=dot)
            # 4) 抬头那一条提亮半档，跟条目区分开
            top_h = self.HEAD_H - 2
            if h > top_h + 6:
                band = im.crop((0, 0, w, top_h))
                band = Image.blend(band, Image.new("RGB", band.size,
                                                   _rgb(C["PANEL3"])), 0.38)
                im.paste(band, (0, 0))
            photo = ImageTk.PhotoImage(im)
            self._photos[key] = photo
            return photo
        except Exception:
            return None

    def _watermark_photo(self, w, h):
        """右下角那只像素小人，缩小 + 压透明度。"""
        if not (_PIL_OK and self._wm and self._wm.is_file()):
            return None
        key = ("wm", w, h)
        if key in self._photos:
            return self._photos[key]
        try:
            im = Image.open(self._wm).convert("RGBA")
            th = max(48, int(h * 0.95))
            tw = max(1, int(im.width * th / float(im.height)))
            im = im.resize((tw, th), Image.NEAREST)
            # 不贴原色（浅色像素会抢字），改成“压印”：用剪影叠一档比底稍亮的暗青
            mask = im.split()[3].point(lambda v: int(v * 0.52))
            im = Image.new("RGBA", im.size, (46, 66, 61, 0))
            im.putalpha(mask)
            layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            # 只露左半身，像从边上探进来的一笔
            layer.alpha_composite(im, (w - tw + int(tw * 0.34), h - th + 2))
            self._photos[key] = layer
            return layer
        except Exception:
            return None

    def _mascot_photo(self, size=18):
        if not (_PIL_OK and self._mascot and self._mascot.is_file()):
            return None
        key = ("m", size)
        if key in self._photos:
            return self._photos[key]
        try:
            im = Image.open(self._mascot).convert("RGBA")
            im = im.resize((size, size), Image.NEAREST)
            photo = ImageTk.PhotoImage(im)
            self._photos[key] = photo
            return photo
        except Exception:
            return None

    def _dotted(self, c, x0, y, x1):
        """点阵分栏线：3×2 小方块，每第 4 块压暗一档。"""
        x, i = x0, 0
        while x < x1 - 3:
            fill = self.C["PX_GOLD"] if (i % 4) else self.C["PX_DIM"]
            c.create_rectangle(x, y, x + 3, y + 2, fill=fill, outline="")
            x += 6
            i += 1

    def _corners(self, c, w, h):
        """四角像素括号，跟卡片那套一套。"""
        arm, th = 11, 2
        gold, dim = self.C["PX_GOLD"], self.C["PX_DIM"]
        for (ox, oy, sx, sy, col) in (
                (1, 1, 1, 1, gold), (w - 1, 1, -1, 1, dim),
                (1, h - 1, 1, -1, dim), (w - 1, h - 1, -1, -1, gold)):
            c.create_rectangle(min(ox, ox + sx * arm), min(oy, oy + sy * th),
                               max(ox, ox + sx * arm), max(oy, oy + sy * th),
                               fill=col, outline="")
            c.create_rectangle(min(ox, ox + sx * th), min(oy, oy + sy * arm),
                               max(ox, ox + sx * th), max(oy, oy + sy * arm),
                               fill=col, outline="")
        c.create_rectangle(arm - 3, arm - 3, arm - 1, arm - 1,
                           fill=self.C["GOLD_SOFT"], outline="")

    def _icon_photo(self, path, size=14):
        """菜单条目左侧的小图标，像素化放大。"""
        if not (_PIL_OK and path and Path(path).is_file()):
            return None
        key = ("i", str(path), size)
        if key in self._photos:
            return self._photos[key]
        try:
            im = Image.open(path).convert("RGBA")
            im = im.resize((size, size), Image.NEAREST)
            photo = ImageTk.PhotoImage(im)
            self._photos[key] = photo
            return photo
        except Exception:
            return None

    def _build(self):
        C = self.C
        f = self._font()
        fb = tkfont.Font(family=C["FONT_T"], size=9, weight="bold")
        # 只要有一项带图标，整列都留出图标位，避免文字参差不齐
        has_icon = any(it.get("icon") for it in self._items if it["kind"] == "item")
        indent = self.PAD + (28 if has_icon else 12)
        w = f.measure(self._title) + self.PAD * 2 + 24
        for it in self._items:
            if it["kind"] == "item":
                w = max(w, f.measure(it["label"]) + indent + self.PAD + 6)
        w = max(150, int(w))
        h = self.HEAD_H + self.PAD
        for it in self._items:
            h += self.ITEM_H if it["kind"] == "item" else self.SEP_H
        self._mw, self._mh = w, h
        self.geometry("%dx%d" % (w, h))

        c = self.canvas
        c.delete("all")
        c.configure(width=w, height=h)
        photo = self._bg_photo(w, h)
        if photo is not None:
            c.create_image(0, 0, anchor="nw", image=photo)
        else:
            c.create_rectangle(0, 0, w, h, fill=C["PANEL2"], outline="")
        c.create_rectangle(0, 0, w - 1, h - 1, outline=C["LINE"], width=1)
        c.create_rectangle(3, 3, w - 4, h - 4, outline=C["PX_DIM"], width=1)
        self._corners(c, w, h)

        x = self.PAD
        icon = self._mascot_photo(18)
        if icon is not None:
            c.create_image(x, 7, anchor="nw", image=icon)
            x += 23
        c.create_text(x, 17, anchor="w", text=self._title, fill=C["GOLD"], font=fb)
        self._dotted(c, self.PAD, self.HEAD_H - 7, w - self.PAD)

        hl = c.create_rectangle(1, 1, w - 2, 2, fill=C["PANEL3"], outline="",
                                state="hidden")
        cur = c.create_rectangle(3, 1, 5, 2, fill=C["GOLD"], outline="",
                                 state="hidden")
        y = self.HEAD_H
        for idx, it in enumerate(self._items):
            if it["kind"] == "sep":
                self._dotted(c, self.PAD + 2, y + 4, w - self.PAD - 2)
                y += self.SEP_H
                continue
            col = it["color"] or (C["TEXT"] if it["enabled"] else C["DIM"])
            if has_icon:
                pic = self._icon_photo(it.get("icon"), 14)
                if pic is not None:
                    c.create_image(self.PAD + 4, y + (self.ITEM_H - 14) // 2,
                                   anchor="nw", image=pic)
            tid = c.create_text(indent, y + self.ITEM_H // 2, anchor="w",
                                text=it["label"], fill=col, font=f)
            row = (y, y + self.ITEM_H, tid, col, it["enabled"])
            self._rows.append(row)
            self._by_idx[idx] = row
            y += self.ITEM_H
        self._hl, self._cur = hl, cur
        self._built = True

    # ------------------------------------------------------------ 交互
    def _row_at(self, y):
        for idx, row in self._by_idx.items():
            if row[0] <= y < row[1]:
                return idx
        return -1

    def _set_hover(self, idx):
        if idx == self._hover:
            return
        self._hover = idx
        c = self.canvas
        for _i, row in self._by_idx.items():
            c.itemconfigure(row[2], fill=row[3])
        if idx < 0 or idx not in self._by_idx:
            c.itemconfigure(self._hl, state="hidden")
            c.itemconfigure(self._cur, state="hidden")
            c.configure(cursor="")
            self._hover = -1
            return
        row = self._by_idx[idx]
        c.coords(self._hl, 1, row[0] + 1, self._mw - 2, row[1] - 1)
        c.coords(self._cur, 3, row[0] + 5, 5, row[1] - 5)
        c.itemconfigure(self._hl, state="normal")
        c.itemconfigure(self._cur, state="normal")
        c.itemconfigure(row[2], fill=self.C["GOLD"])
        c.configure(cursor="hand2")

    def _on_motion(self, event):
        idx = self._row_at(event.y)
        if idx >= 0 and not self._by_idx[idx][4]:
            idx = -1
        self._set_hover(idx)

    def _on_click(self, event):
        if not (0 <= event.x <= self._mw and 0 <= event.y <= self._mh):
            self.close()
            return
        idx = self._row_at(event.y)
        if idx < 0:
            self.close()                       # 点在空白处：收起
            return
        if not self._by_idx[idx][4]:
            return                              # 分栏标题/禁用项：不动作，也不收
        self._activate_index(idx)

    def _activate_index(self, idx, restore_focus=False):
        cmd = self._items[idx].get("command")
        self.close(restore_focus=restore_focus)
        if cmd is not None:
            try:
                cmd()
            except Exception:
                import traceback
                traceback.print_exc()

    # ------------------------------------------------------------ 键盘操作
    def _enabled_indices(self):
        return [i for i in sorted(self._by_idx) if self._by_idx[i][4]]

    def _move_hover(self, step, absolute=None):
        """上下键移动金色游标（跳过禁用项），首尾循环；Home/End 直达。"""
        if not self._active:
            return "break"
        indices = self._enabled_indices()
        if not indices:
            return "break"
        if absolute is not None:
            pos = 0 if absolute == 0 else len(indices) - 1
        elif self._hover in indices:
            pos = (indices.index(self._hover) + step) % len(indices)
        else:
            pos = (0 if step >= 0 else len(indices) - 1) % len(indices)
        self._set_hover(indices[pos])
        return "break"

    def _on_escape_key(self, _event=None):
        self.close(restore_focus=True)
        return "break"

    def _on_accept_key(self, _event=None):
        if self._active and self._hover in self._by_idx and self._by_idx[self._hover][4]:
            self._activate_index(self._hover, restore_focus=True)
        return "break"

    def tk_popup(self, x, y, entry=""):
        if not self._built:
            self._build()
        x, y = int(x), int(y)
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            x = max(2, min(x, sw - self._mw - 8))
            y = max(2, min(y, sh - self._mh - 8))
        except tk.TclError:
            pass
        self.geometry("+%d+%d" % (x, y))
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except tk.TclError:
            pass
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self._active = True
        self._dismiss_armed = False
        self._schedule_dismiss_watch()

    # ------------------------------------------------------------ 点外面收起
    def _schedule_dismiss_watch(self):
        """轮询全局鼠标按键，补上 Tk 本地 grab 看不到的“点去别的程序”。"""
        if self._dismiss_job is not None:
            try:
                self.after_cancel(self._dismiss_job)
            except tk.TclError:
                pass
            self._dismiss_job = None
        if not self._active:
            return
        try:
            self._dismiss_job = self.after(30, self._poll_outside_click)
        except tk.TclError:
            self._dismiss_job = None

    @staticmethod
    def _mouse_buttons_down():
        try:
            import ctypes
            user32 = ctypes.windll.user32
            # 左、右、中键和两个 X 键；高位置 1 表示当前按下。
            return any(user32.GetAsyncKeyState(vk) & 0x8000
                       for vk in (0x01, 0x02, 0x04, 0x05, 0x06))
        except Exception:
            return False

    def _pointer_is_inside(self):
        try:
            px, py = self.winfo_pointerxy()
            x, y = self.winfo_rootx(), self.winfo_rooty()
            return x <= px < x + self._mw and y <= py < y + self._mh
        except tk.TclError:
            return True

    def _poll_outside_click(self):
        self._dismiss_job = None
        if not self._active:
            return
        down = self._mouse_buttons_down()
        if not self._dismiss_armed:
            # 打开菜单的这一下单击通常还按着；等它松开后才开始算“下一次点击”。
            if not down:
                self._dismiss_armed = True
        elif down and not self._pointer_is_inside():
            self.close()
            return
        self._schedule_dismiss_watch()

    def _on_focus_out(self, _event=None):
        if not self._active:
            return
        try:
            self.after_idle(self._dismiss_if_focus_left)
        except tk.TclError:
            pass

    def _dismiss_if_focus_left(self):
        if not self._active:
            return
        try:
            focus = self.focus_get()
        except (tk.TclError, KeyError):
            focus = None
        if focus is None:
            self.close()
            return
        try:
            if focus.winfo_toplevel() is not self:
                self.close()
        except tk.TclError:
            pass

    def close(self, restore_focus=False):
        self._active = False
        callback, trigger = self._on_close, self._trigger
        self._on_close = None
        if self._dismiss_job is not None:
            try:
                self.after_cancel(self._dismiss_job)
            except tk.TclError:
                pass
            self._dismiss_job = None
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
        if callback is not None:
            try:
                callback()
            except Exception:
                pass
        if restore_focus and trigger is not None:
            try:
                # 菜单刚销毁时 Tk 可能把焦点掉回根窗口；用 focus_force 把
                # 键盘焦点明确交还触发按钮（只在 Esc/回车这类键盘关闭时走这里）。
                trigger.focus_force()
            except tk.TclError:
                pass
