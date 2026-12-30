# -*- coding: utf-8 -*-
"""艾琳 · 军师开屏。

墨绿石墨底 + 四角像素括号 + 像素小小艾琳 + 一条逐格亮起的金条。
尺寸跟着军师主窗走：铺满主窗那块屏幕区域，把还没画完的主页完全盖住，
灯笼条亮满、淡出之后才露出主页。

调用顺序：
  1. 主窗先 withdraw；
  2. 按主窗的固定摆放算法算出它将要占的屏幕矩形，开屏先铺上去（box=）；
  3. AdvisorApp 构造完 → fit_to_root() 把开屏贴齐主窗真实边框 → 亮主窗（被盖住）
     → start() 播动画 → 淡出露主页。
"""
import queue
import threading
import time
import tkinter as tk
from pathlib import Path

import ai_config

BG = "#0d1413"
PANEL = "#17211f"
GOLD = "#e8c07c"
GOLD_SOFT = "#c9a86c"
TEXT = "#e9efec"
MUTED = "#9aaba7"
DIM = "#70837f"
LINE = "#384a46"
PX_GOLD = "#c9a86c"
PX_SPARK = "#7d6a44"
PX_DIM = "#2f4a45"
EDGE = "#070d0c"
SLOT = "#182423"

BOX = 22                 # 进度条格子数
BAR_W, BAR_GAP = 8, 3
STEP_MS = 65             # 每格间隔 → 22 格约 1.4 秒

AVATAR = Path(__file__).resolve().parent.parent / "素材" / "头像" / "小牌_记忆.png"
AVATAR_GIF = Path(__file__).resolve().parent.parent / "素材" / "头像" / "开屏_艾琳行走.gif"
SPLASH_FPS = 24          # 与她行走动画的 24 帧/秒对齐
AVATAR_Y_SHIFT = 16      # GIF 里她脚底在 y=238，图中心偏上，整体下移一点才显得居中

_FRAME_CACHE = {}


def _disp_size(asz):
    """开屏图标边长。取 2 的整数倍尺寸，最近邻缩放不糊像素块。"""
    if asz >= 160:
        return 256
    if asz >= 80:
        return 128
    return 64


def _load_gif_first(path, size):
    """只解首帧：开屏一上来就有图，剩下的帧随后补上，别拖慢亮相。"""
    if not Path(path).is_file():
        return None
    try:
        from PIL import Image, ImageTk
        with Image.open(path) as im:
            im.seek(0)
            img = im.convert("RGBA")
            if img.size != (size, size):
                img = img.resize((size, size), Image.Resampling.NEAREST)
            return ImageTk.PhotoImage(img)
    except Exception:
        return None


def _load_gif_frames(path, size):
    """把 GIF 拆成等尺寸帧（NEAREST 缩放），供开屏逐帧播放。"""
    key = (str(path), size)
    if key in _FRAME_CACHE:
        return _FRAME_CACHE[key]
    if not Path(path).is_file():
        return None
    try:
        from PIL import Image, ImageSequence, ImageTk
        frames = []
        with Image.open(path) as im:
            for f in ImageSequence.Iterator(im):
                img = f.convert("RGBA")
                if img.size != (size, size):
                    img = img.resize((size, size), Image.Resampling.NEAREST)
                frames.append(ImageTk.PhotoImage(img))
    except Exception:
        return None
    if not frames:
        return None
    _FRAME_CACHE[key] = frames
    return frames

def _decode_gif_thread(path, size, out):
    """后台线程把 GIF 拆成定尺寸的 RGBA 原始字节，主线程只管造图。

    解码 + 缩放都在线程里做，主线程每次只花几毫秒造一张 PhotoImage，
    她的步子就不会被这几十帧的解码拖得走走停停。"""
    try:
        from PIL import Image, ImageSequence
        with Image.open(path) as im:
            for fr in ImageSequence.Iterator(im):
                img = fr.convert("RGBA")
                if img.size != (size, size):
                    img = img.resize((size, size), Image.Resampling.NEAREST)
                out.put(img.tobytes())
    except Exception:
        pass
    finally:
        out.put(None)          # 结束标记


_FONT_CACHE = {}


def _fonts(root):
    if not _FONT_CACHE:
        try:
            import font_setup
            body, display = font_setup.resolve(root)
        except Exception:
            body, display = "Microsoft YaHei UI", "Microsoft YaHei UI"
        _FONT_CACHE["body"] = body
        _FONT_CACHE["display"] = display
    return _FONT_CACHE["body"], _FONT_CACHE["display"]


def enabled(cfg=None):
    """开屏开关（设置窗口里改，存配置）。"""
    try:
        return bool(ai_config.splash_settings(cfg).get("enabled"))
    except Exception:
        return True


def expected_box(root):
    """按主窗的固定摆放算法，先算出它将要占的屏幕矩形（含标题栏和边框）。

    只在主窗还没建出来的时候用，好让开屏一上来就铺在正确的位置上。
    """
    try:
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    except tk.TclError:
        sw, sh = 1920, 1080
    w = min(730, max(660, sw - 1180)) if sw >= 1700 else min(730, sw - 24)
    h = min(968, sh - 34)
    x = sw - w - 14 if sw >= 1168 + w + 24 else max(8, sw - w - 8)
    y = max(8, (sh - h) // 2)
    # 客户区 → 窗口矩形：Win10/11 的隐形边框 6~8px、标题栏 31px
    return (x - 4, y - 2, w + 28, h + 42)


def _root_window_box(root):
    """主窗当前的真实屏幕矩形（含标题栏），拿不到就退回 winfo 估算。"""
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        # 64 位下 HWND 是 8 字节，不声明 argtypes 会被截断成 int
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetAncestor.restype = wintypes.HWND
        u.GetWindowRect.argtypes = [wintypes.HWND,
                                    ctypes.POINTER(wintypes.RECT)]
        u.GetWindowRect.restype = wintypes.BOOL
        hwnd = wintypes.HWND(int(root.winfo_id()))
        top = u.GetAncestor(hwnd, 2) or hwnd          # GA_ROOT
        r = wintypes.RECT()
        if u.GetWindowRect(top, ctypes.byref(r)):
            w, h = r.right - r.left, r.bottom - r.top
            if w > 200 and h > 200:
                return (r.left, r.top, w, h)
    except Exception:
        pass
    try:
        x, y = root.winfo_rootx(), root.winfo_rooty()
        w, h = root.winfo_width(), root.winfo_height()
        if w > 200 and h > 200:
            return (x - 8, y - 31, w + 16, h + 39)
    except tk.TclError:
        pass
    return None


class Splash:
    def __init__(self, root, box=None):
        self.parent = root
        body, display = _fonts(root)
        self.f_body, self.f_display = body, display

        if box is None:
            try:
                sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
            except tk.TclError:
                sw, sh = 1920, 1080
            box = ((sw - 520) // 2, max(40, (sh - 340) // 3), 520, 340)
        self.bx, self.by = int(box[0]), int(box[1])
        self.w, self.h = max(240, int(box[2])), max(200, int(box[3]))

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-alpha", 1.0)
        self.win.configure(bg=BG)
        self.win.geometry("%dx%d+%d+%d" % (self.w, self.h, self.bx, self.by))
        self.canvas = tk.Canvas(self.win, width=self.w, height=self.h, bg=BG,
                                highlightthickness=0, bd=0)
        self.canvas.pack()

        self._photo = None
        self._frames = None
        self._img_id = None
        self._fi = 0
        self._anim_job = None
        self._anim_t0 = None
        self._pending = None
        self._gif_q = None
        self._gif_size = 0
        self._frames_buf = []
        self._bar = []
        self._job = None
        self._on_done = None
        self._on_full = None
        self._prefill = 0
        self.win.bind("<Button-1>", lambda _e: self.finish())

        self._draw_static()
        try:
            self.win.update()          # 构造期没有事件循环，主动画一帧出来
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ 几何
    def set_box(self, x, y, w, h):
        """换一块屏幕区域（主窗立起来之后用来贴齐它）。"""
        w, h = max(240, int(w)), max(200, int(h))
        x, y = int(x), int(y)
        if (x, y, w, h) == (self.bx, self.by, self.w, self.h):
            return
        self.bx, self.by, self.w, self.h = x, y, w, h
        try:
            self.win.geometry("%dx%d+%d+%d" % (w, h, x, y))
            self.canvas.configure(width=w, height=h)
        except tk.TclError:
            return
        self._redraw()

    def fit_to_root(self):
        """把开屏贴齐主窗的真实边框（含标题栏），做到完全盖住主页。"""
        box = _root_window_box(self.parent)
        if box:
            x, y, w, h = box
            # 往外多铺 2px，连主窗的高光边和圆角一起盖住，不留缝
            self.set_box(x - 2, y - 2, w + 4, h + 4)

    def raise_top(self):
        """主窗也是 topmost：用 win32 直接把开屏顶到最上层（tk 的 lift 对游离窗不够稳）。"""
        try:
            self.win.attributes("-topmost", True)
        except tk.TclError:
            return
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            u.GetAncestor.restype = wintypes.HWND
            u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND,
                                       ctypes.c_int, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, wintypes.UINT]
            u.SetWindowPos.restype = wintypes.BOOL
            hwnd = wintypes.HWND(int(self.win.winfo_id()))
            top = u.GetAncestor(hwnd, 2) or hwnd
            HWND_TOPMOST = wintypes.HWND(-1)
            SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
            u.SetWindowPos(top, HWND_TOPMOST, 0, 0, 0, 0,
                           SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
        except Exception:
            pass
        try:
            self.win.lift()
        except tk.TclError:
            pass

    def _redraw(self):
        try:
            self.canvas.delete("all")
        except tk.TclError:
            return
        self._photo = None
        self._bar = []
        self._draw_static()
    # ------------------------------------------------------------------ 画面
    def _layout(self):
        """按当前尺寸算各块的位置；矮的时候就退回小牌那一套。"""
        w, h = self.w, self.h
        cx = w // 2
        if h < 460:
            return {"avatar": (cx, 122, min(132, max(48, w // 4))),
                    "title": (cx, 232), "sub": (cx, 264),
                    "bar": (cx, 296), "foot": (cx, h - 22),
                    "pad": 12, "arm": 28}
        asz = min(208, max(104, w // 4))     # 32 的整数倍左右，像素不糊
        disp = _disp_size(asz)               # 实际显示边长（2 的幂，NEAREST 缩放）
        ay = int(h * 0.42) + AVATAR_Y_SHIFT
        ty = ay + disp // 2 + 44             # 标题压在她脚下，别重叠
        by = int(h * 0.70)
        return {"avatar": (cx, ay, asz),
                "title": (cx, ty), "sub": (cx, ty + 32),
                "bar": (cx, by), "foot": (cx, by + 46),
                "pad": 22, "arm": 44}

    def _draw_static(self):
        c = self.canvas
        w, h = self.w, self.h
        lay = self._layout()
        c.create_rectangle(0, 0, w - 1, h - 1, outline=EDGE)
        c.create_rectangle(1, 1, w - 2, h - 2, outline=PX_DIM)

        # 四角像素括号，跟顶栏小牌一个语言
        pad, arm = lay["pad"], lay["arm"]
        for left in (True, False):
            for top in (True, False):
                x = pad if left else w - 1 - pad
                y = pad if top else h - 1 - pad
                dx = arm if left else -arm
                dy = arm if top else -arm
                c.create_line(x, y, x + dx, y, fill=PX_GOLD, width=2)
                c.create_line(x, y, x, y + dy, fill=PX_GOLD, width=2)
                rx = x - 1 if left else x + dx + 1
                ry = y - 1 if top else y + dy + 1
                c.create_rectangle(rx, ry, rx + 1, ry + 1,
                                   fill=PX_SPARK, outline="")

        # 中央：像素小艾琳的行走动画（首帧先出，其余帧随后补；NEAREST 缩放不糊）
        self._stop_anim()
        ax, ay, asz = lay["avatar"]
        size = _disp_size(asz)
        frames = _FRAME_CACHE.get((str(AVATAR_GIF), size))
        if frames:
            self._frames = frames
            self._fi = 0
            self._img_id = c.create_image(ax, ay, image=frames[0])
            self._anim_t0 = time.monotonic()
        else:
            first = _load_gif_first(AVATAR_GIF, size)
            if first is not None:
                self._frames = None
                self._pending = size
                self._photo = first          # 保住引用，别被回收
                self._img_id = c.create_image(ax, ay, image=first)
                try:
                    # 350ms 后再补帧：构造期 win.update() 会把到期的定时器也跑掉，
                    # 间隔太短等于没延后，开屏就得等 30 帧解码完才亮相。
                    self._anim_job = self.win.after(350, self._finish_frames)
                except tk.TclError:
                    self._anim_job = None
            else:
                self._frames = None
                photo = self._load_avatar(asz)
                if photo is not None:
                    self._photo = photo
                    c.create_image(ax, ay, image=photo)
                else:
                    c.create_rectangle(ax - asz // 3, ay - asz // 3,
                                       ax + asz // 3, ay + asz // 3,
                                       outline=PX_GOLD, width=2)
                    c.create_text(ax, ay, text="艾", fill=GOLD,
                                  font=(self.f_display, 30, "bold"))

        c.create_text(lay["title"][0], lay["title"][1], text="艾琳", fill=GOLD,
                      font=(self.f_display, 30, "bold"))
        c.create_text(lay["sub"][0], lay["sub"][1],
                      text="ELONA AI 军师  ·  PLUS 2.30", fill=MUTED,
                      font=(self.f_body, 10))

        # 进度条：一条凹槽，格子一个个点亮
        total = BOX * BAR_W + (BOX - 1) * BAR_GAP
        x0 = (w - total) // 2
        y0 = lay["bar"][1]
        c.create_rectangle(x0 - 3, y0 - 3, x0 + total + 2, y0 + 6,
                           outline=EDGE, fill="")
        self._bar = []
        for i in range(BOX):
            bx = x0 + i * (BAR_W + BAR_GAP)
            self._bar.append(c.create_rectangle(
                bx, y0, bx + BAR_W - 1, y0 + 3,
                fill=PX_GOLD if i < self._prefill else SLOT, outline=""))

        c.create_text(lay["foot"][0], lay["foot"][1], text="灯笼点亮中…",
                      fill=DIM, font=(self.f_body, 8))
        self._ensure_pulse()     # 她开场就走起来，不挂靠进度条

    def _load_avatar(self, size):
        path = AVATAR
        if not path.is_file():
            return None
        try:
            from PIL import Image, ImageTk
            with Image.open(path) as src:
                img = src.convert("RGBA")
                k = max(1, size // max(1, img.width))
                img = img.resize((img.width * k, img.height * k),
                                 Image.Resampling.NEAREST)
                return ImageTk.PhotoImage(img)
        except Exception:
            return None

    # ------------------------------------------------------------------ 动画
    def _finish_frames(self):
        """启动后台解码，主线程一小张一小张地接过来，谁也不许长时间占住手。"""
        self._anim_job = None
        size = getattr(self, "_pending", None)
        if not size or not Path(AVATAR_GIF).is_file():
            return
        self._pending = None
        self._gif_size = size
        self._frames_buf = []
        self._gif_q = queue.Queue()
        try:
            th = threading.Thread(target=_decode_gif_thread,
                                  args=(str(AVATAR_GIF), size, self._gif_q),
                                  name="splash-frames", daemon=True)
            th.start()
        except Exception:
            self._gif_q = None
            return
        try:
            self._anim_job = self.win.after(1, self._pump_frames)
        except tk.TclError:
            self._anim_job = None

    def _pump_frames(self):
        """一次只接手一帧（约 4ms），立刻还手给走路动画。"""
        self._anim_job = None
        q = getattr(self, "_gif_q", None)
        if q is None:
            return
        if not self._alive():
            self._gif_q = None
            return
        try:
            from PIL import Image, ImageTk
        except Exception:
            self._end_frames()
            return
        try:
            data = q.get_nowait()
        except queue.Empty:
            data = b""                       # 线程还没解出来，稍后再来
        if data is None:
            self._end_frames()
            return
        if data:
            try:
                img = Image.frombytes("RGBA", (self._gif_size, self._gif_size), data)
                self._frames_buf.append(ImageTk.PhotoImage(img))
            except Exception:
                self._end_frames()
                return
        try:
            self._anim_job = self.win.after(6, self._pump_frames)
        except tk.TclError:
            self._anim_job = None

    def _end_frames(self):
        """帧备齐：接上走路动画，并把整套帧缓存起来，重绘时不必再解。"""
        self._gif_q = None
        buf, self._frames_buf = self._frames_buf, []
        if not buf:
            return
        self._frames = buf
        self._fi = 0
        if self._gif_size:
            _FRAME_CACHE[(str(AVATAR_GIF), self._gif_size)] = buf
        if self._img_id is not None:
            try:
                self.canvas.itemconfigure(self._img_id, image=buf[0])
            except tk.TclError:
                return
        self._anim_t0 = time.monotonic()     # 从这一帧重新计时
        self._ensure_pulse()

    def _ensure_pulse(self):
        """只保留一个时钟：走路与进度条都挂在它上面。"""
        if getattr(self, "_job", None) is not None:
            return
        try:
            self._job = self.win.after(16, self._pulse)
        except tk.TclError:
            self._job = None

    def _pulse(self):
        """一个时钟同时推动她走路和进度条。

        走路的帧号按真实时间算，不靠"每次 +1"，所以某一拍被进度条重绘
        挤掉时会自动追上去，她始终匀速往前走，不会停一下等人。"""
        self._job = None
        if not self._alive():
            return
        now = time.monotonic()

        if self._frames and self._img_id is not None and self._anim_t0 is not None:
            n = len(self._frames)
            idx = int((now - self._anim_t0) * SPLASH_FPS) % n
            if idx != self._fi:
                self._fi = idx
                try:
                    self.canvas.itemconfigure(self._img_id, image=self._frames[idx])
                except tk.TclError:
                    return

        t0 = getattr(self, "_t0", None)
        if t0 is not None:
            if self._lit < BOX:
                want = min(BOX, int((now - t0) * 1000.0 / STEP_MS) + 1)
                if self._lit < want:
                    try:
                        self.canvas.itemconfigure(self._bar[self._lit], fill=PX_GOLD)
                    except (tk.TclError, IndexError):
                        return
                    self._lit += 1
            elif self._on_full is not None:
                # 亮满、还没淡出：先把底下的主窗亮出来画好，淡出时看到的就是成品主页
                cb, self._on_full = self._on_full, None
                if callable(cb):
                    try:
                        cb()
                    except Exception:
                        pass
                self._job = self.win.after(900, self._fade_out, None)   # 给主窗留足首次绘制的时间，别在它还是白板时淡出
                return

        # 下一次唤醒只按"下一帧"的时刻算：进度条那一格晚几十毫秒点亮看不出来，
        # 但她每一步都得踩在准点上，这才是顺不顺的关键。
        wait = 0.06
        if self._frames and self._anim_t0 is not None:
            step = 1.0 / SPLASH_FPS
            nxt = self._anim_t0 + (int((now - self._anim_t0) * SPLASH_FPS) + 1) * step
            wait = nxt - now
        try:
            self._job = self.win.after(max(1, int(wait * 1000 + 0.5)), self._pulse)
        except tk.TclError:
            self._job = None

    def _stop_anim(self):
        self._anim_t0 = None
        job, self._anim_job = getattr(self, "_anim_job", None), None
        if job is not None:
            try:
                self.win.after_cancel(job)
            except Exception:
                pass
        if self._gif_q is not None:           # 半路被打断：后台线程自己会收尾
            self._gif_q = None
            self._frames_buf = []

    # ------------------------------------------------------------------ 动画
    def set_dim(self, a=0.985):
        """把开屏压到近乎不透明（1.5% 透光，肉眼看不出）。

        被窗口整块盖住的主窗，Windows 压根不会给它发重绘，
        所以得让底下"露一丝光"，主窗才会在盖子底下把自己画完。"""
        self._base = a
        try:
            self.win.attributes("-alpha", a)
        except tk.TclError:
            pass

    def start(self, done=None, on_full=None):
        self._on_done = done
        self._on_full = on_full
        self._t0 = time.monotonic()      # 按真实时间推进，主线程忙时总时长也不变
        self._lit = getattr(self, "_prefill", 0)
        self._ensure_pulse()

    def _fade_out(self, t0=None):
        if not self._alive():
            return
        if t0 is None:
            t0 = time.monotonic()
        a = getattr(self, "_base", 1.0) - (time.monotonic() - t0) / 0.22
        if a <= 0:
            self.finish()
            return
        try:
            self.win.attributes("-alpha", a)
        except tk.TclError:
            self.finish()
            return
        self._job = self.win.after(16, self._fade_out, t0)

    # ------------------------------------------------------------------ 收尾
    def _alive(self):
        try:
            return bool(self.win.winfo_exists())
        except tk.TclError:
            return False

    def finish(self):
        self._stop_anim()
        job, self._job = self._job, None
        if job is not None:
            try:
                self.win.after_cancel(job)
            except Exception:
                pass
        try:
            self.win.destroy()
        except Exception:
            pass
        cb, self._on_done = self._on_done, None
        if callable(cb):
            try:
                cb()
            except Exception:
                pass


def show(root, done=None, autostart=True, box=None):
    """建一块开屏；autostart=False 时只显示首帧，等外部调 start()。"""
    try:
        s = Splash(root, box=box)
    except Exception:
        if callable(done):
            done()
        return None
    s._on_done = done
    if autostart:
        s.start(done)
    return s
