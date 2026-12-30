# -*- coding: utf-8 -*-
"""艾琳 · AI 军师的引擎（纯本地）。

三条独立流水线：
  1. 进程发现 + 只读内存读取（cdata/gdata → 回合、日期、位置、HP/MP/SP、金币…）
  2. 窗口截图 + Windows 自带中文 OCR（读当前剧情/对白）
  3. 通过 http://127.0.0.1:11434 的本地 Ollama 模型生成回答

本模块不写任何游戏文件。窗口只在内存里读；OCR 图片只写 AI军师/runtime。
"""
from __future__ import annotations

import ctypes
import copy
import gzip
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from array import array
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
ROOT = HERE.parent                 # AI军师/
GAME_DIR = ROOT.parent             # elonaplus2.30/

import elona_state as es  # noqa: E402
from PIL import Image, ImageGrab  # noqa: E402
import lore  # noqa: E402
import inventory_state as invs  # noqa: E402
import npc_state as npcs  # noqa: E402
import shop_state as shops  # noqa: E402
import quest_state as quests  # noqa: E402
import dungeon_state  # noqa: E402
import world_map  # noqa: E402
import ai_config  # noqa: E402
import language_reply  # noqa: E402
import save_slots  # noqa: E402
import refresh_policy  # noqa: E402

RUNTIME = ROOT / "runtime"
RUNTIME.mkdir(exist_ok=True)
GAME_EXE = GAME_DIR / "elonaplus_free.exe"
OCR_PS1 = HERE / "ocr_image.ps1"
PS_EXE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"),
                      r"System32\WindowsPowerShell\v1.0\powershell.exe")
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.environ.get("ELONA_ADVISOR_MODEL", "qwen2.5:7b")
PROCESS_NAME = "elonaplus_free.exe"
CREATE_NO_WINDOW = 0x08000000


def log(message):
    try:
        with open(RUNTIME / "engine.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message) + "\n")
    except OSError:
        pass


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowDC.argtypes = [wintypes.HWND]
user32.GetWindowDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [wintypes.HWND, ctypes.c_void_p]
user32.ReleaseDC.restype = ctypes.c_int
user32.PrintWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.UINT]
user32.PrintWindow.restype = wintypes.BOOL

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.restype = wintypes.BOOL
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
gdi32.GetDIBits.restype = ctypes.c_int


# --------------------------------------------------------------------------
# 进程与窗口发现
# --------------------------------------------------------------------------
class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
    ]


kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = wintypes.BOOL
kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def find_game_pid():
    snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                if pe.szExeFile.lower() == PROCESS_NAME:
                    return int(pe.th32ProcessID)
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return None


def find_game_window(pid):
    found = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, lparam):
        p = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, buf, 128)
            if buf.value.lower() == "hspwnd0":
                found.append(int(hwnd))
        return True

    user32.EnumWindows.argtypes = [EnumProc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.EnumWindows(EnumProc(cb), 0)
    return found[0] if found else None


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


def _print_window_image(hwnd, x, y, w, h):
    """用 PrintWindow(PW_RENDERFULLCONTENT) 直接取游戏窗口的像素。

    这样即使 DSH / 军师窗口盖在游戏上面，也能读到完整画面，不必抢前台焦点。
    """
    hdc = None
    mdc = None
    bmp = None
    old = None
    try:
        hdc = user32.GetWindowDC(hwnd)
        if not hdc:
            return None
        mdc = gdi32.CreateCompatibleDC(hdc)
        bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
        if not mdc or not bmp:
            return None
        old = gdi32.SelectObject(mdc, bmp)
        if not user32.PrintWindow(hwnd, mdc, 2):
            return None
        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0
        buf = ctypes.create_string_buffer(w * h * 4)
        got = gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        if got != h:
            return None
        img = Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).copy()
        return img, (x, y, x + w, y + h)
    finally:
        if old:
            try:
                gdi32.SelectObject(mdc, old)
            except Exception:
                pass
        if bmp:
            gdi32.DeleteObject(bmp)
        if mdc:
            gdi32.DeleteDC(mdc)
        if hdc:
            user32.ReleaseDC(hwnd, hdc)


def grab_game_window(hwnd):
    """返回 (PIL RGB image, window_rect) 或 (None, None)（最小化/取不到时）。

    首选 PrintWindow：窗口被别的程序遮挡时也能拿到完整游戏画面。
    PrintWindow 若失败（少见），才退回到屏幕抓取。
    """
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None, None
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None, None
    w, h = r.right - r.left, r.bottom - r.top
    if w < 300 or h < 200:
        return None, None
    try:
        got = _print_window_image(hwnd, r.left, r.top, w, h)
        if got is not None and got[0].getbbox() is not None:
            return got
    except Exception:
        pass
    try:
        img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
        return img.convert("RGB"), (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None, None


def is_foreground_window(hwnd):
    """当前前台顶层窗口是否就是这个游戏窗口。"""
    if not hwnd:
        return False
    try:
        return int(user32.GetForegroundWindow() or 0) == int(hwnd)
    except Exception:
        return False


def grab_visible_game_window(hwnd):
    """只在前台、可见且未最小化时做一次普通屏幕复制，供 OCR 快速预检。

    不走 PrintWindow：PrintWindow 会让目标游戏窗口同步重绘整幅画面，走路时
    周期性调用容易造成一顿一顿。画面可能带顶层 HUD 覆盖，所以它只用于判断
    “现在像不像对白/是否还是同一页”；真正送 OCR 的像素仍由 grab_game_window
    用 PrintWindow 取无遮挡原图。取不到或不在前台时返回 (None, None)。
    """
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None, None
    if not is_foreground_window(hwnd):
        return None, None
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None, None
    w, h = r.right - r.left, r.bottom - r.top
    if w < 300 or h < 200:
        return None, None
    try:
        img = ImageGrab.grab(bbox=(r.left, r.top, r.right, r.bottom), all_screens=True)
        if img is None or img.getbbox() is None:
            return None, None
        return img.convert("RGB"), (r.left, r.top, r.right, r.bottom)
    except Exception:
        return None, None


# --------------------------------------------------------------------------
# 截图分类 + OCR
# --------------------------------------------------------------------------
def screen_kind(img):
    """判断当前画面是否像剧情/对白；返回 ('dialog'|'narration'|None)。"""
    w, h = img.size
    # 1) 羊皮纸色对话框：采样中心偏下的 48px 方块均值
    patch = img.crop((w // 2 - 24, int(h * 0.55) - 24, w // 2 + 24, int(h * 0.55) + 24))
    m = patch.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    if abs(m[0] - 203) <= 22 and abs(m[1] - 180) <= 22 and abs(m[2] - 117) <= 28:
        return "dialog"
    # 2) 黑烟上的白色旁白：中央区域有足够多亮像素
    import numpy as np
    c = np.asarray(img.crop((int(0.2 * w), int(0.2 * h), int(0.8 * w), int(0.8 * h))), dtype="int16")
    bright = int((c.min(axis=2) > 180).sum())
    return "narration" if bright >= 900 else None


def _sig(img, kind):
    import numpy as np
    w, h = img.size
    if kind == "dialog":
        box = (int(0.25 * w), int(0.279 * h), int(0.762 * w), int(0.711 * h))
        small = img.crop(box).resize((48, 32), Image.Resampling.BOX).convert("L")
    else:
        small = img.crop((int(0.2 * w), int(0.2 * h), int(0.8 * w), int(0.8 * h))).resize(
            (64, 36), Image.Resampling.BOX).convert("L")
    return np.asarray(small, dtype="int16")


def _cjk_count(s):
    return sum(1 for c in s if "\u4e00" <= c <= "\u9fff")


def _clean_ocr_text(line_text):
    return re.sub(r"\s+", "", line_text or "").replace("_", "").strip()


def ocr_image(img, kind, tag="screen"):
    """把 PIL 图交给 Windows.Media.Ocr（通过 PowerShell 5.1），返回清洗后的中文文本。"""
    w, h = img.size
    if kind == "dialog":
        box = (int(0.25 * w), int(0.279 * h), int(0.762 * w), int(0.711 * h))
        crop = img.crop(box)
        work = crop.resize((crop.width * 2, crop.height * 2), Image.Resampling.LANCZOS)
    else:
        # 旁白字体小：放大 1.5 倍后 Windows OCR 明显更准（仍按归一化坐标过滤行）
        work = img.resize((round(w * 1.5), round(h * 1.5)), Image.Resampling.LANCZOS)
    inp = RUNTIME / (tag + "_ocr_in.png")
    outp = RUNTIME / (tag + "_ocr_out.json")
    work.save(inp, "PNG")
    if outp.exists():
        try:
            outp.unlink()
        except OSError:
            pass
    cp = subprocess.run(
        [PS_EXE, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-File", str(OCR_PS1), "-Path", str(inp), "-OutFile", str(outp)],
        capture_output=True, timeout=35, creationflags=CREATE_NO_WINDOW)
    if cp.returncode != 0 or not outp.exists():
        err = (cp.stderr or cp.stdout or b"").decode("gbk", errors="replace")[:300]
        raise RuntimeError("Windows OCR 调用失败: " + err)
    obj = json.loads(outp.read_text(encoding="utf-8-sig"))
    lines = []
    if kind == "narration":
        for ln in obj.get("lines", []):
            words = ln.get("words", [])
            if not words:
                continue
            xs = [wo.get("x", 0) for wo in words]
            xe = [wo.get("x", 0) + wo.get("w", 0) for wo in words]
            ys = [wo.get("y", 0) for wo in words]
            ye = [wo.get("y", 0) + wo.get("h", 0) for wo in words]
            cx = (min(xs) + max(xe)) / 2 / work.width
            cy = (min(ys) + max(ye)) / 2 / work.height
            # 旁白只画在屏幕中央的黑烟上；这个窄窗口可挡住右侧别的窗口透出来的文字
            if 0.28 <= cx <= 0.60 and 0.22 <= cy <= 0.45:
                t = _clean_ocr_text(ln.get("text", ""))
                if t and _cjk_count(t) >= 2 and not re.search(r"More|ElonaPlus|EIonaPlus", t, re.I):
                    lines.append(t)
    else:
        for ln in obj.get("lines", []):
            t = _clean_ocr_text(ln.get("text", ""))
            if not t or _cjk_count(t) < 2:
                continue
            if re.search(r"待续|More|ElonaPlus|EIonaPlus", t, re.I):
                continue
            lines.append(t)
    text = "\n".join(lines).strip()
    # 防 OCR 噪声：Windows OCR 对旁白常吞掉标点，所以只要求足够的中文字符数
    if kind == "narration":
        ok = len(text) >= 10 and _cjk_count(text) >= 8
    else:
        ok = _cjk_count(text) >= 5
    return text if ok else ""


# --------------------------------------------------------------------------
# 状态构建 / 本地模型
# --------------------------------------------------------------------------
def make_state(pid, bases, c, g, adata=None, inv=None, npc_data=None, shop_data=None,
               ground_items=None, turnin_quests=None, dungeon=None):
    player = {k: int(c[i]) for k, i in es.CDATA_FIELDS}
    conditions = {n: int(c[i]) for i, n in es.CONDITION_FIELDS if c[i] != 0}
    gd = {k: int(g[i]) for k, i in es.GDATA_FIELDS}
    try:
        world_id = int(g[850]) if len(g) > 850 else None
    except (TypeError, ValueError, IndexError):
        world_id = None
    st = {
        "read_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "game_pid": pid,
        "date": f"{gd['year']}/{gd['month']}/{gd['day']}",
        "clock": f"{gd['hour']:02d}:{gd['minute']:02d}:{gd['second']:02d}",
        "turn": gd["turn"],
        "world_position": [gd["world_x"], gd["world_y"]],
        "world_cursor": [gd["world_x"], gd["world_y"]],
        "world_id": world_id,
        "area_id": gd["area"],
        "area_name": es.AREA_NAMES.get(gd["area"], f"area#{gd['area']}"),
        "map_level": gd["map_level"],
        "weather_id": gd["weather"],
        "player": player,
        "conditions": conditions,
        "debug": {"bases": {k: hex(v) for k, v in bases.items()}},
    }
    if adata is not None:
        try:
            st["random_dungeons"] = world_map.random_dungeons_from_adata(adata)
        except Exception:
            st["random_dungeons"] = []
        try:
            # 城内 / 地城里 GDATA_WORLD_X/Y 可能是旧光标；用当前地点的 adata 坐标。
            resolved = world_map.resolved_world_position(
                gd["area"], st["world_position"], adata, region_id=world_id)
            if resolved is not None:
                st["world_position"] = [int(resolved[0]), int(resolved[1])]
        except Exception:
            pass
    try:
        st["area_name"] = world_map.current_place_name(st)
    except Exception:
        pass
    if inv is not None:
        st["inventory"] = inv
        st["inventory_summary"] = list(invs.summary_lines(inv))
    if ground_items is not None:
        # 当前地图地面物品（只读 inv[5080..5479]）；没有读到就不写这个键，
        # 以免把“读取失败”伪装成“地上没有东西”。
        st["ground_items"] = ground_items
    if npc_data is not None:
        st["nearby_npcs"] = npc_data
    if shop_data is not None:
        st["shop"] = shop_data
    if turnin_quests is not None:
        # 仅包含 qdata 状态 3（目标已完成、尚未交付）的委托；领奖后由游戏清除。
        st["turnin_quests"] = turnin_quests
    if dungeon is not None:
        # 随机地城的只读导览：楼梯位置 / Boss 状态；仅本帧有效。
        st["dungeon"] = dungeon
    return st


def state_brief(st, include_inventory=True, flags=None):
    if not st:
        return "【实时状态】尚未连接游戏。"
    p = st["player"]
    conds = "，".join(f"{k} 强度{v}" for k, v in (st.get("conditions") or {}).items()) or "无异常"
    burden = round(100 * p["inventory_weight"] / p["carry_limit"]) if p.get("carry_limit") else 0
    f = flags or {}

    def on(name):
        return bool(f.get(name, True))

    lines = ["【实时状态｜内存读取】"]
    if on("state_location"):
        area_name = str(st.get("area_name") or "").strip()
        if (not area_name) or area_name.lower().startswith("area#"):
            # 游戏内存只给了内部代号时，模型曾把 area#15（地图层1）猜成“地城一层”。
            # 保留代号供核对，同时把“不知道”写明白，避免把代号误当地名。
            lines.append(f"地点：未识别地区 {area_name or '（未读到代号）'}（只有内部地区代号，地图层{st.get('map_level', '?')}；"
                         "不得猜成地名、城镇、城市或地城，地图层也不等于地城层数），"
                         f"游戏日期 {st.get('date', '?')}，时间 {st.get('clock', '?')}，回合 {st.get('turn', '?')}")
        else:
            lines.append(f"地点：{area_name}（地图层{st['map_level']}），游戏日期 {st['date']}，时间 {st['clock']}，回合 {st['turn']}")
        lines.append(f"地图坐标 x={p['x']}, y={p['y']}")
    if on("state_vitals"):
        lines.append(f"HP {p['hp']}/{p['max_hp']}｜MP {p['mp']}/{p['max_mp']}｜体力SP {p['sp']}/{p['max_sp']}")
    if on("state_progress"):
        lines.append(f"Lv{p['level']}｜当前经验 {p.get('exp', 0)}｜距离下一级还需 {p['exp_to_next']} 经验")
    if on("state_wealth"):
        lines.append(f"金币 {p['gold']} gp｜白金币 {p['platinum']} pp｜速度 {p['speed']}｜负重约 {burden}%")
    if on("state_conditions"):
        lines.append(f"状态：{conds}")
    if not any(on(k) for k in ("state_location", "state_vitals", "state_progress",
                               "state_wealth", "state_conditions", "state_npcs", "state_shop")):
        lines.append("（已启用实时状态总开关，但所有状态明细子项都未勾选，本次不发送状态内容。）")
    text = "\n".join(lines)
    if include_inventory and "inventory" in st:
        text += "\n\n" + invs.ai_brief(st["inventory"])
    elif include_inventory:
        text += "\n\n【行囊与装备｜内存只读】本次尚未读到行囊数据。"
    if on("state_npcs"):
        text += "\n\n" + npcs.ai_brief(st.get("nearby_npcs"))
    if on("state_shop") and st.get("shop"):
        text += "\n\n" + shops.ai_brief(st.get("shop"))
    return text


SYSTEM_PROMPT = """你是「艾琳」，ElonaPlus 2.30 汉化版里陪伴旅人的 AI 军师。你博学、温柔、有点俏皮，称玩家为「旅人」，自称「我」。

你会收到四类资料：
[A]【实时状态】从游戏内存读到的事实。
[B]【最近画面文本】从游戏画面 OCR 读到的当前剧情/对白（可能有少量识别错字，请凭上下文自然理解，不要挑错字）。
[C]【游戏文本摘录】来自当前版本游戏 data/talk.txt 与 book.txt 的原文或摘录。
[D]【行囊与装备｜内存只读】从当前游戏内存读到的玩家物品、装备槽和属性。

请遵守：
1. 聊当前局面时，只用 [A][B] 的事实，不虚构没看到的敌人、物品、任务或数值。
2. 被问城市或世界历史时，先用 [C] 回答，可引用居民的话。游戏文本没写的具体建城年份、人物、事件，要明说“游戏文本没有记载”，不要把猜测当成正史。
3. 被要求讲小故事时，可以以“艾琳编的矿镇小故事”的口吻，结合矿井、库莱姆酒、盗贼团、冒险者、矿工生活等已知元素，讲 80~160 字的小故事，并说一句“这是我编来解闷的，不是官方设定”。
4. 用简体中文，自然口语，2~4 个短段；除非被问细节，一般不超过 240 字。不用 Markdown 标题，不要提到“大语言模型/提示词/数据来源代号”，可以说“我读到这一刻的画面”。
5. 如果旅人只问“现在怎么办”，结合状态给 1~3 条具体、不过度冒险的小建议。
6. 被问背包、装备时，只用 [D] 里读到的物品和数值，不补造没读到的装备、道具或属性；未识别的物品按读到的外观名说（例如“红色的药水”），不要擅自说成确定的高级物品。你只是军师：可以建议下一步，但不要说已经替旅人装备、使用、丢弃或买下了东西。"""

# 无论用户把自己的 prompt_template 改成什么风格，这段程序级事实底线始终追加在
# system 消息末尾。它只约束“不要把程序没有读到的资料说成事实”，不改变人格/口吻。
FACT_GUARD = """【资料判读底线｜程序注入，始终有效】
1. 地点名称只认【实时状态】明确写出的名字。若写“未识别地区 / area#数字”或只有地图层编号，就如实说“这里的具体地名我没读到”，不要猜地城、地堡、城镇、城市或任何地名；地图层不等于地城层数。
2. 行囊、装备和持有物只认【行囊与装备｜内存只读】的清单及已装备栏。画面 OCR 里的“拾起道具 / 道具名称”只是提示文字，不等于已捡起或已经放进背包；站在物品上、打开或使用界面也不算持有。没出现在清单里的东西，不要说旅人刚拿到、收下或带着它，也不要据此催他清包。
3. 附近人物只认【附近人物｜内存只读｜当前地图】列出的名字、身份、态度和相对位置；没读到就说没读到，不要编造没出现的人物、对话、商店库存或仓库物品。该清单是当前地图的只读观察，不代表能操控他们。
4. 商店库存只认【当前商店货架｜内存只读｜打开买入界面时读取】这一段。没有这一段（没打开买入界面或未读到）就明说没读到，不要补货；里面的货也不是旅人的行囊或家里仓库。买价是估算、只作参考，不要替旅人买、卖或使用任何东西。
5. 资料没写的事不要补造；不知道就自然地说不知道。"""


PROACTIVE_PASS = "SILENCE"


def proactive_nudge(gap, turn=None, turn_notes=None):
    """主动搭话时作为最后一条 user 指令；不写进对话历史，也不冒充旅人提问。

    turn / turn_notes 把话题钉在触发这次搭话的回合：
      - turn       本回合的游戏回合数；
      - turn_notes 上次回话之后、到本回合为止这条路上真实见到的事（可省略）。
    """
    where = ""
    if turn is not None:
        try:
            where = f"现在是第 {int(turn)} 回合。"
        except (TypeError, ValueError):
            where = ""
    notes = str(turn_notes or "").strip()
    if notes:
        notes = "\n【这段路上的回合见闻｜从上次回话后到触发回合】\n" + notes[:1000]
    return (
        "【主动搭话 · 这次由艾琳先开口】"
        f"旅人已经安静地行动了 {int(gap)} 个游戏回合，没有向你提问。"
        "这一次不是旅人提问，而是你想先向旅人搭一句话。" + where + notes +
        "\n请优先从与触发回合所对应的此刻状态、最近画面和上面的回合见闻里找一个自然的话头；"
        "没有合适的，才轻轻接一句你们聊过的旧话。像一起赶路的旅伴那样，"
        "1~3 个短句，不超过 90 字。不要报数值、不要复述状态栏、不要给建议或安排下一步、"
        "不要重复你上一条说过的话；也不要说“过了多少回合、多久没说话”这类计时的话。"
        "如果这个回合确实没有自然的、合适的话，就只回复 SILENCE，不要多说一个字。"
    )


def is_proactive_pass(answer):
    """模型用约定的沉默标记表示这次不开口。"""
    s = (answer or "").strip()
    if not s:
        return False
    norm = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "", s).upper()
    return norm in (PROACTIVE_PASS, "沉默", "SILENCE沉默", "沉默SILENCE")


_PET_ZONE_WORDS = {
    "head": "头顶", "face": "脸", "arm": "手臂", "chest": "胸部",
    "belly": "腹部", "thigh_root": "大腿根部", "thigh": "大腿",
    "calf": "小腿", "foot": "脚",
    # 旧版桌宠可能还会发这两个粗分区；只做兼容，新桌宠不再产生。
    "body": "身子", "lower": "下身",
}


def clip_interaction_reply(text, max_chars=30):
    """把触碰回应截到上限内。只在模型没按提示词收住时兜底，尽量不截断半句。

    字数按最终可见文字算（动作描写和标点也计）。优先在句末标点处收尾，
    找不到合适的句末再退到逗号/空白，最后才硬截并补省略号。
    """
    s = str(text or "").strip()
    try:
        limit = max(10, min(120, int(max_chars)))
    except (TypeError, ValueError):
        limit = 30
    if len(s) <= limit:
        return s

    def _at_or_after_floor(cut, floor):
        return cut >= floor

    floor = max(4, int(limit * 0.45))
    sentence_cut = 0
    for i, ch in enumerate(s[:limit], 1):
        if ch in "。！？!?…":
            sentence_cut = i
    if sentence_cut and _at_or_after_floor(sentence_cut, floor):
        return s[:sentence_cut].rstrip()

    soft_cut = 0
    for i, ch in enumerate(s[:limit], 1):
        if ch in "，、；;：:,. ":
            soft_cut = i
    if soft_cut and _at_or_after_floor(soft_cut, floor):
        return s[:soft_cut].rstrip("，、；;：:,. ") + "…"

    return s[:max(0, limit - 1)].rstrip() + "…"


def pet_interaction_nudge(event, max_chars=30):
    """桌宠被点击/抚摸/拖动时的内部指令；不冒充旅人说的话，也不进历史。"""
    event = event if isinstance(event, dict) else {}
    kind = str(event.get("kind") or "poke")
    zone = _PET_ZONE_WORDS.get(str(event.get("zone") or ""), "身子")
    try:
        distance = int(event.get("distance_px") or 0)
    except (TypeError, ValueError):
        distance = 0
    try:
        limit = max(10, min(120, int(max_chars)))
    except (TypeError, ValueError):
        limit = 30
    if kind == "drag":
        action = f"用鼠标把你（桌宠）拖动了一小段（约 {distance} 像素），然后放了下来"
    elif kind == "pat":
        action = f"按住你的{zone}轻轻摸了摸"
    else:
        action = f"用鼠标轻轻戳了戳你的{zone}"
    return (
        "【桌宠互动 · 这一次是旅人在碰你，不是提问】"
        f"刚才旅人{action}。请以艾琳本人的身份自然地接一下这句话："
        f"可以小声嗔一句、撒个小娇，或者笑着回应；只回 1 句很短的话，"
        f"整段不超过 {limit} 字（动作描写和标点也计入）。"
        "不要提到鼠标、点击、程序、提示词或“互动事件”，不要报数值，不要重复上一条。"
        "如果此刻确实不想或不便开口，就只回复 SILENCE。"
    )


def extract_text_lines(obj):
    return "\n".join(_clean_ocr_text(x.get("text", "")) for x in obj.get("lines", []))


def build_messages(state, story, question, history=None, area_id=None, config=None, stats=None,
                   memory_text="", live2d_prompt="", map_prompt="", clothing_prompt=""):
    """组装对话。提示词模板、动态资料开关、历史轮数均来自 配置/advisor_config.json。

    模板可用占位符：{state} {inventory} {story} {lore} {memory} {personality}
    对话历史通过 messages 列表送入，不写进系统提示词。
    独立的性格提示词层来自配置 personality_prompt（旧配置缺少这个键时用
    ai_config.DEFAULT_PERSONALITY_PROMPT；显式留空则关闭这一层）。主提示词里写了
    {personality} 就替换在该位置；没写就固定接在主提示词之后、自定义对话与长期记忆之前。
    live2d_prompt 是本次真实对话临时附在系统提示词末尾的桌宠表演说明，由
    live2d_director 在已启用并取得能力清单后生成；默认空串时完全不改提示词。
    map_prompt 是本次真实对话临时的世界地图说明，由 world_map 根据实时只读资料生成；
    默认空串时不改提示词，也绝不写进长期配置、记忆或人设。
    clothing_prompt 是本次临时附上的衣物三层状态摘要 + 标记规则，由 clothing_state 生成；
    同样只活在这一次请求里，不写配置、不写记忆。
    """
    cfg = config if config is not None else ai_config.load_config()
    flags = cfg.get("context") or {}

    def enabled(name, default=True):
        return bool(flags.get(name, default))

    area = area_id if area_id is not None else (state or {}).get("area_id", 5)
    if enabled("include_state"):
        state_ctx = state_brief(state, include_inventory=False, flags=flags)
    else:
        state_ctx = "（本次没有启用实时状态。）"
    if enabled("include_inventory"):
        if state and "inventory" in state:
            show_eq = bool(flags.get("inventory_equipment", True))
            show_bag = bool(flags.get("inventory_bag", True))
            if not show_eq and not show_bag:
                inv_ctx = "【行囊与装备｜内存只读】\n（已启用行囊总开关，但装备槽和背包物品两个子项都没有勾选，本次不发送物品明细。）"
            else:
                try:
                    max_items = max(1, min(99, int(flags.get("inventory_max_items", 99) or 99)))
                except (TypeError, ValueError):
                    max_items = 99
                inv_ctx = invs.ai_brief(
                    state["inventory"],
                    include_equipment=show_eq,
                    include_bag=show_bag,
                    include_details=bool(flags.get("inventory_details", True)),
                    max_items=max_items,
                )
        else:
            inv_ctx = "【行囊与装备｜内存只读】\n本次尚未读到行囊数据。"
    else:
        inv_ctx = "（本次没有启用行囊与装备。）"
    if enabled("include_story"):
        story_ctx = (story or "").strip()
        try:
            story_limit = max(80, min(600, int(flags.get("story_max_chars", 360))))
        except (TypeError, ValueError):
            story_limit = 360
        if len(story_ctx) > story_limit:
            story_ctx = story_ctx[:story_limit] + "…"
        notice = ("（OCR 读自游戏画面，可能会有识别误差；请结合上下文自然理解。）\n"
                  if enabled("story_ocr_notice", True) else "")
        story_text = ("【最近画面文本｜OCR】\n" + notice +
                      (story_ctx or "（现在没有识别到新的对白或旁白，旅人可能正在城镇/地图上探索。）"))
    else:
        story_text = "（本次没有启用最近画面文本。）"
    if enabled("include_lore"):
        pack = lore.lore_pack(area, question)
        # 非本地档案主题的轻量补充检索
        if area != 5 and not any(k in question for k in ("韦尔尼斯", "矿镇", "煤矿", "这个城市", "本镇")):
            for s in lore.search(question, limit=2):
                cand = "\n【检索原文】" + s
                if len(pack) + len(cand) < 700:
                    pack += cand
        lore_text = "【游戏文本摘录｜来自本机当前版本】\n" + pack
    else:
        lore_text = "（本次没有启用游戏文本摘录。）"

    memory_text = (memory_text or "").strip()
    template = cfg.get("prompt_template") or ai_config.DEFAULT_PROMPT
    # 独立的「艾琳的性格提示词」层：旧配置没有这个键时用内置默认；显式留空则关闭。
    raw_personality = cfg.get("personality_prompt")
    if not isinstance(raw_personality, str):
        raw_personality = ai_config.DEFAULT_PERSONALITY_PROMPT
    personality_text = raw_personality.strip()
    mapping = {"state": state_ctx, "inventory": inv_ctx, "story": story_text,
               "lore": lore_text, "memory": memory_text or "（本次没有召回长期记忆。）",
               "personality": personality_text}
    if state:
        p = state.get("player") or {}
        mapping.update({
            "area": str(state.get("area_name", "")),
            "turn": str(state.get("turn", "")),
            "date": str(state.get("date", "")),
            "clock": str(state.get("clock", "")),
            "hp": f"{p.get('hp', '?')}/{p.get('max_hp', '?')}",
            "gold": str(p.get("gold", "")),
        })
    # 用 re.sub 一次替换，避免资料正文里碰巧出现的花括号被再次展开
    sys_msg = re.sub(r"\{(\w+)\}", lambda m: mapping.get(m.group(1), m.group(0)), template)
    # 性格层固定位于主提示词之后、补充对话与记忆之前；主提示词自己用 {personality}
    # 指定了位置（或显式留空关闭）时，不再自动追加，避免重复。
    if personality_text and "{personality}" not in template:
        sys_msg = sys_msg.rstrip() + "\n\n" + personality_text
    extra = str(cfg.get("custom_dialogue") or "").strip()
    if extra:
        sys_msg += "\n\n【旅人的补充对话要求】\n" + extra[:800]
    # 记忆 1.0：用户改过的提示词没有 {memory} 占位符时，自动把召回的记忆接在末尾；
    # 如果用户自己写了 {memory}，就只在该位置替换，不重复追加。
    if memory_text and "{memory}" not in template:
        sys_msg += "\n\n" + memory_text
    # 即使用户精简/重写了模板，也不能让模型把内部地区代号或 OCR 拾取提示当成事实。
    if FACT_GUARD not in sys_msg:
        sys_msg += "\n\n" + FACT_GUARD
    # 回复语言只由本次请求的配置决定：默认中文完全不加字；日语模式用末尾守卫
    # 覆盖模板里旧的“只说简体中文”，不修改用户保存的 prompt_template。
    language_prompt = language_reply.language_guard(cfg.get("language"))
    if language_prompt and language_prompt not in sys_msg:
        sys_msg += "\n\n" + language_prompt
    # 地图说明只在本次请求有效；没有可识别位置时调用方传入空串，提示词保持原样。
    map_instruction = str(map_prompt or "").strip()
    if map_instruction:
        sys_msg += "\n\n" + map_instruction
    # 衣物状态只在本次请求有效：临时穿脱不进配置、记忆或人设。
    clothing_instruction = str(clothing_prompt or "").strip()
    if clothing_instruction:
        sys_msg += "\n\n" + clothing_instruction
    # Live2D 表演说明只存在于本次请求的 system 消息里；不写配置、记忆或人设。
    performance_prompt = str(live2d_prompt or "").strip()
    if performance_prompt:
        sys_msg += "\n\n" + performance_prompt
    # 默认带最近 2 轮（4条）对话，每条截到 180 字，守住 2048 token 上下文
    trimmed = []
    if enabled("include_history"):
        turns = max(0, int(flags.get("history_turns", 2) or 0))
        try:
            turn_chars = max(80, min(300, int(flags.get("history_turn_chars", 180))))
        except (TypeError, ValueError):
            turn_chars = 180
        source = (history or [])
        if enabled("history_include_assistant", True):
            selected = source[-turns * 2:] if turns else []
        else:
            selected = [h for h in source if h.get("role") == "user"][-turns:] if turns else []
        for h in selected:
            c = (h.get("content") or "").strip()
            if len(c) > turn_chars:
                c = c[:turn_chars] + "…"
            trimmed.append({"role": h["role"], "content": c})
    user_msg = question.strip()
    # 按当前模型的上下文窗口裁掉最旧的历史消息。Qwen 对中文约 1 字 0.6~0.8 token，
    # 这里保守按 1 字≈0.7 token 估算，并给回答长度与系统开销留出余量。
    active_p = ai_config.get_provider(cfg)
    if active_p.get("kind") == "ollama":
        try:
            n_ctx = int(active_p.get("num_ctx") or 4096)
            n_out = int(active_p.get("max_tokens") or 500)
            budget_chars = max(1800, int(n_ctx * 1.45) - n_out - 160)
        except (TypeError, ValueError):
            budget_chars = 4000
    else:
        # 云端模型上下文一般更大；仍做一个温和上限，避免把整本故事书发上去
        budget_chars = 6000
    while len(sys_msg) + len(user_msg) + sum(len(x["content"]) for x in trimmed) > budget_chars and trimmed:
        trimmed.pop(0)
    messages = [{"role": "system", "content": sys_msg}] + trimmed + [{"role": "user", "content": user_msg}]
    if stats is not None:
        stats.update({
            "state_chars": len(state_ctx) if enabled("include_state") else 0,
            "inventory_chars": len(inv_ctx) if enabled("include_inventory") else 0,
            "story_chars": len(story_text) if enabled("include_story") else 0,
            "lore_chars": len(lore_text) if enabled("include_lore") else 0,
            "memory_chars": len(memory_text),
            "history_chars": sum(len(x["content"]) for x in trimmed),
            "system_chars": len(sys_msg),
            "total_chars": len(sys_msg) + len(user_msg) + sum(len(x["content"]) for x in trimmed),
            "messages": len(messages),
        })
    return messages


def ollama_tags(timeout=2.0):
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=timeout) as r:
            obj = json.loads(r.read().decode("utf-8"))
        return [m.get("name", "") for m in obj.get("models", [])]
    except Exception:
        return []


def ask_ollama(messages, model=MODEL, timeout=180, num_predict=300, temperature=0.65,
               num_ctx=2048):
    body = json.dumps({
        "model": model, "messages": messages, "stream": False,
        "options": {"temperature": temperature, "num_predict": num_predict,
                    "top_p": 0.9, "num_ctx": num_ctx},
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(OLLAMA + "/api/chat", data=body,
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            obj = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"Ollama HTTP {e.code}: {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError("连接不到本地 Ollama（127.0.0.1:11434），请确认 Ollama 已启动。") from e
    ans = (obj.get("message", {}) or {}).get("content", "").strip()
    ec = obj.get("eval_count", 0) or 0
    ed = obj.get("eval_duration", 0) or 0
    return {"answer": ans, "model": model, "tokens": ec,
            "tokens_per_sec": round(ec / (ed / 1e9), 1) if ed and ec else None,
            "seconds": round(time.time() - t0, 2)}


# --------------------------------------------------------------------------
# 后台引擎
# --------------------------------------------------------------------------
class AdvisorEngine:
    """启动两个 daemon 线程；所有给 UI 的消息走 self.q (queue.Queue)。"""

    def __init__(self):
        self.q = queue.Queue()
        self.stop_event = threading.Event()
        self.pid = None
        self.hwnd = None
        self.mem = None
        self.bases = {}
        self.arrays = {}
        self.inv_base = None
        self.name_base = None
        self.quest_base = None
        self._dungeon_cache = {}
        self.state = None
        # 现实时钟：只有成功读到当前游戏状态时才为 True；等待/断线/退出都为 False。
        self.game_alive = False
        self.save_id = None
        self.save_dir = None
        self.story = ""
        self.story_kind = ""
        self.story_time = ""
        self.shop_menu = None          # OCR: "买入道具" open; monitor reads stock only then
        self._shop_menu_at = 0.0      # 最近一次确认为买入画面的时刻（抗单帧抓屏抖动）
        self.negotiation = None        # 玩家交涉技能，来自本次存档 sdata.s1（只读）
        self.lock = threading.Lock()
        self._was_waiting = False
        self._last_error = ""
        # OCR 画面签名缓存必须随每次断开/重连作废：若重连快到 OCR 线程没
        # 撞见 mem is None，旧签名会让它一直 skip，把刚被清掉的 shop_menu
        # 留在 None（商店界面明明还开着却不再显示货架）。
        self._ocr_epoch = 0
        # 让“确认仍是同一代次 → 写入 OCR 结果”与断线清状态互斥；
        # 只在发布短结果时持有，OCR 本身和截图都不在锁里执行。
        self._ocr_state_lock = threading.RLock()
        self._state_file = RUNTIME / "state_latest.json"
        self._last_write = 0.0
        # 快层（坐标/回合/HP/MP/状态）每拍都读；慢层（行囊/附近人物/委托/
        # 地城/商店）由这个闸门合并到约 1.5 秒一次，并在换地图/停下等时刻立即补读。
        self._refresh_gate = refresh_policy.HeavyRefreshGate(interval=1.5)
        self._slow_cache = {}

    def emit(self, event_kind, **kw):
        kw["type"] = event_kind
        self.q.put(kw)

    def start(self):
        threading.Thread(target=self._monitor_loop, name="memory-monitor", daemon=True).start()
        threading.Thread(target=self._ocr_loop, name="story-ocr", daemon=True).start()

    def stop(self):
        self.stop_event.set()
        self.game_alive = False
        try:
            if self.mem:
                self.mem.close()
        except Exception:
            pass

    # ---- 内存监控线程 ----
    def _monitor_loop(self):
        while not self.stop_event.is_set():
            pid = find_game_pid()
            if not pid:
                if self.pid is not None or not self._was_waiting:
                    self._was_waiting = True
                    self._drop_connection()
                    self.emit("status", state="waiting", message="等待 ElonaPlus 启动…")
                self.stop_event.wait(1.0)
                continue
            if self.mem is None:
                self._was_waiting = False
                self.emit("status", state="connecting",
                          message=f"检测到 ElonaPlus（PID {pid}），正在定位角色数据…")
                try:
                    mem = es.GameMemory(pid)
                    chosen = None
                    for slot_dir in save_slots.valid_save_dirs():
                        try:
                            arrays = {n: es.load_save_ints(n, str(slot_dir)) for n in ("cdata", "adata", "gdata")}
                            bases, diag = es.locate(mem, arrays)
                        except Exception:
                            continue
                        if "cdata" in bases and "gdata" in bases:
                            chosen = (slot_dir, arrays, bases, diag)
                            break
                    if chosen is None:
                        mem.close()
                        raise RuntimeError("还没能找到与任何存档槽匹配的 cdata/gdata（游戏尚未读完存档？）")
                    slot_dir, arrays, bases, diag = chosen
                    self.mem = mem
                    self.pid = pid
                    self.save_id = slot_dir.name
                    self.save_dir = str(slot_dir)
                    self.arrays = arrays
                    self.bases = bases
                    self.inv_base = None
                    try:
                        inv_save = es.load_save_ints("inv", str(slot_dir))
                        self.inv_base, inv_diff = invs.locate_inventory(mem, inv_save)
                        if self.inv_base is None:
                            log("inventory locate failed; diff=" + str(inv_diff))
                    except Exception as e:
                        log("inventory locate error: " + repr(e))
                    self.name_base = None
                    try:
                        self.name_base = npcs.locate_name_table(mem, str(slot_dir))
                        if self.name_base is None:
                            log("name table locate failed; NPC names unavailable")
                        else:
                            log("name table located: " + hex(self.name_base))
                    except Exception as e:
                        log("name table locate error: " + repr(e))
                    self.quest_base = None
                    try:
                        self.quest_base = quests.locate_qdata(mem, str(slot_dir))
                        if self.quest_base is None:
                            log("turn-in quest table locate failed; HUD quest card unavailable")
                        else:
                            log("turn-in quest table located: " + hex(self.quest_base))
                    except Exception as e:
                        log("turn-in quest table locate error: " + repr(e))
                    # 注意：这里不能清 shop_menu。OCR 线程在 attach 定位
                    # 途中就可能已经确认了“买入道具”；attach 末尾再清空会
                    # 把刚读到的商店状态丢掉，而且签名缓存会阻止它重算。
                    # 断开连接时 _drop_connection 已经负责清空。
                    self.negotiation = None
                    try:
                        sdata = es.load_save_ints("sdata", str(slot_dir))
                        if len(sdata) > shops.NEGOTIATION_INDEX:
                            self.negotiation = int(sdata[shops.NEGOTIATION_INDEX])
                    except Exception as e:
                        log("negotiation read error: " + repr(e))
                    self._last_error = ""
                    self.emit("connected", pid=pid, bases={k: hex(v) for k, v in bases.items()},
                              save_id=self.save_id, save_dir=self.save_dir,
                              scan_seconds=round(diag.get("_seconds", 0), 1))
                except Exception as e:
                    msg = str(e)
                    if msg != self._last_error:
                        self.emit("status", state="connecting", message=f"正在等待可读取的游戏存档…（{msg}）")
                        self._last_error = msg
                    self._drop_connection()
                    self.stop_event.wait(1.6)
                    continue
            # 已连接：读角色数组
            try:
                # 存档只有 57 个角色槽；地图临时 NPC 在第 57–244 槽，监控必须读全 245 槽。
                # 只读内存，不改写；读不到就继续用旧状态/等待下一次刷新。
                cdata_count = max(len(self.arrays["cdata"]), npcs.MAX_CHARA_TOTAL * npcs.CHARA_STRIDE)
                cdata_raw = self.mem.read(self.bases["cdata"], cdata_count * 4)
                gdata_raw = self.mem.read(self.bases["gdata"], len(self.arrays["gdata"]) * 4)
                if cdata_raw is None or gdata_raw is None:
                    raise RuntimeError("读取失败（游戏可能正在切换存档/退出）")
                c = array("i"); c.frombytes(cdata_raw)
                g = array("i"); g.frombytes(gdata_raw)
                adata = None
                adata_base = self.bases.get("adata") if isinstance(self.bases, dict) else None
                if adata_base:
                    try:
                        adata_raw = self.mem.read(
                            adata_base, len(self.arrays.get("adata") or []) * 4)
                        if adata_raw is not None:
                            adata = array("i"); adata.frombytes(adata_raw)
                    except Exception as e:
                        log("adata read error: " + repr(e))
                # ---- 分层刷新：判断这一拍是只读快层，还是连慢层一起读 ----
                # es.CDATA_FIELDS 是有序 (name, index) 列表；x=1、y=2。
                position = (int(c[1]), int(c[2]))
                place = (
                    int(g[20]) if len(g) > 20 else None,
                    int(g[22]) if len(g) > 22 else None,
                    int(g[850]) if len(g) > 850 else None,
                )
                shop_menu = self.shop_menu
                heavy_due = self._refresh_gate.due(
                    time.monotonic(), place=place, position=position, shop_menu=shop_menu)
                if heavy_due:
                    inv_items = None
                    ground_items = None
                    if self.inv_base:
                        try:
                            inv_items = invs.read_inventory(self.mem, self.inv_base)
                        except Exception as e:
                            log("inventory read error: " + repr(e))
                        try:
                            ground_items = invs.read_ground_items(self.mem, self.inv_base)
                        except Exception as e:
                            log("ground items read error: " + repr(e))
                    try:
                        npc_data = npcs.read_nearby(
                            self.mem, c, save_dir=self.save_dir, name_base=self.name_base)
                    except Exception as e:
                        npc_data = None
                        log("nearby npc read error: " + repr(e))
                    turnin_quests = None
                    if self.quest_base:
                        try:
                            turnin_quests = quests.read_turnin_quests(
                                self.mem, self.quest_base, c, save_dir=self.save_dir,
                                area_id=int(g[20]), map_level=int(g[22]),
                                name_base=self.name_base)
                        except Exception as e:
                            log("turn-in quest read error: " + repr(e))
                    dungeon = None
                    try:
                        dungeon = dungeon_state.read_dungeon_landmarks(
                            mem=self.mem, save_dir=self.save_dir, cdata=c, gdata=g,
                            adata=adata, name_base=self.name_base, cache=self._dungeon_cache)
                    except Exception as e:
                        log("dungeon read error: " + repr(e))
                        fallback_area = int(g[20]) if len(g) > 20 else -1
                        fallback_level = int(g[22]) if len(g) > 22 else 0
                        if dungeon_state.is_random_dungeon(fallback_area, adata):
                            dungeon = {
                                "available": True, "area_id": fallback_area,
                                "level": fallback_level,
                                "map_id": dungeon_state.map_id_for_floor(fallback_area, fallback_level),
                                "stairs_readable": False, "stairs": [],
                                "boss_readable": False, "boss_status": "unreadable", "boss": None,
                            }
                    shop_data = None
                    if shop_menu == "buy" and self.inv_base:
                        try:
                            shop_data = shops.read_active_shop(
                                self.mem, self.inv_base, negotiation=self.negotiation)
                        except Exception as e:
                            log("shop read error: " + repr(e))
                            shop_data = {
                                "active": True, "read_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                "menu": "buy", "item_count": 0, "items": [],
                                "error": str(e),
                            }
                else:
                    # 慢层没到期：沿用上一份完整快照，快层仍用本拍刚读到的值覆盖。
                    slow = self._slow_cache
                    # UI 线程会给收到的 state 写 play_seconds，衣物/心情等观察器也可能
                    # 读到嵌套对象。绝不能把缓存本体交给它们：必须每拍给独立副本，
                    # 否则下一拍组装/序列化时可能撞上 “dictionary changed size”。
                    inv_items = copy.deepcopy(slow.get("inv_items"))
                    ground_items = copy.deepcopy(slow.get("ground_items"))
                    npc_data = copy.deepcopy(slow.get("npc_data"))
                    turnin_quests = copy.deepcopy(slow.get("turnin_quests"))
                    dungeon = copy.deepcopy(slow.get("dungeon"))
                    shop_data = copy.deepcopy(slow.get("shop_data"))
                st = make_state(self.pid, self.bases, c, g, adata=adata,
                                inv=inv_items, npc_data=npc_data, shop_data=shop_data,
                                ground_items=ground_items, turnin_quests=turnin_quests,
                                dungeon=dungeon)
                st["save_id"] = self.save_id
                self.state = st
                self.game_alive = True
                if heavy_due:
                    self._slow_cache = {
                        "inv_items": copy.deepcopy(inv_items),
                        "ground_items": copy.deepcopy(ground_items),
                        "npc_data": copy.deepcopy(npc_data),
                        "turnin_quests": copy.deepcopy(turnin_quests),
                        "dungeon": copy.deepcopy(dungeon),
                        "shop_data": copy.deepcopy(shop_data),
                    }
                    self._refresh_gate.mark_heavy(
                        time.monotonic(), place=place, position=position, shop_menu=shop_menu)
                now = time.time()
                if now - self._last_write > 1.0:
                    self._last_write = now
                    try:
                        tmp = str(self._state_file) + ".tmp"
                        with open(tmp, "w", encoding="utf-8") as f:
                            json.dump(st, f, ensure_ascii=False, indent=1)
                        os.replace(tmp, self._state_file)
                    except OSError:
                        pass
                # 先把这一拍的状态快照落盘，再交给 UI。UI 收到后可以修改自己那份
                # state（如 play_seconds），不会再与后台线程的 json.dump 撞车。
                self.emit("state", state=st)
                self.stop_event.wait(0.4)
            except Exception as e:
                # 保留最近一次状态刷新异常，便于排查内存/读表/渲染路径的问题。
                self._last_refresh_traceback = traceback.format_exc()
                log("state monitor error: " + repr(e) + "\n" + self._last_refresh_traceback)
                self._drop_connection()
                self.emit("status", state="reconnect", message=f"状态刷新暂时中断，正在重连…（{e}）")
                self.stop_event.wait(0.8)

    def _drop_connection(self):
        with self._ocr_state_lock:
            self._ocr_epoch += 1
            try:
                if self.mem is not None:
                    self.mem.close()
            except Exception:
                pass
            self.mem = None
            self.state = None
            self.game_alive = False
            self.bases = {}
            self.inv_base = None
            self.name_base = None
            self.quest_base = None
            self._dungeon_cache = {}
            self.shop_menu = None
            self.negotiation = None
            self.pid = None
            self.save_id = None
            self.save_dir = None
            self._slow_cache = {}
            self._refresh_gate.reset()

    # ---- 读剧情/对白线程 ----
    def _ocr_loop(self):
        last_kind = None
        last_sig = None
        last_text = ""
        seen_epoch = -1
        while not self.stop_event.is_set():
            epoch = self._ocr_epoch
            if seen_epoch != epoch:
                # 重连后同一屏画面仍是“买入道具”：清缓存，强制重新 OCR。
                last_kind, last_sig, last_text, seen_epoch = None, None, "", epoch
            pid = self.pid
            if not pid or self.mem is None:
                last_kind = None; last_sig = None
                self.stop_event.wait(0.5)
                continue
            try:
                hwnd = find_game_window(pid)
                if not hwnd:
                    self.stop_event.wait(0.5)
                    continue
                if epoch != self._ocr_epoch:
                    continue
                self.hwnd = hwnd
                # 高频预检只做便宜的前台屏幕复制；PrintWindow 会让游戏同步重绘，
                # 绝不能每 0.4 秒都对它调用。后台/最小化时完全不截图。
                if not is_foreground_window(hwnd):
                    self.stop_event.wait(0.6)
                    continue
                img, rect = grab_visible_game_window(hwnd)
                if img is None:
                    self.stop_event.wait(0.6)
                    continue
                if epoch != self._ocr_epoch:
                    continue
                kind = screen_kind(img)
                if kind is None:
                    # 只有明确看不到对白/买入画面才清签名；普通走路画面不会触发
                    # PrintWindow 或 OCR。若刚读到的货架只是抓帧抖动，保留几秒。
                    last_kind = None
                    last_sig = None
                    last_text = ""
                    with self._ocr_state_lock:
                        if epoch != self._ocr_epoch:
                            continue
                        if self.shop_menu == "buy" and time.time() - self._shop_menu_at > 6.0:
                            self.shop_menu = None
                    self.stop_event.wait(0.8)
                    continue
                import numpy as np
                sig = _sig(img, kind)
                if last_kind == kind and last_sig is not None and last_sig.shape == sig.shape:
                    if float(np.mean(np.abs(sig - last_sig))) < 1.0:
                        # 同一页（对白或商店）仍在：只花了廉价屏幕复制的开销。
                        self.stop_event.wait(0.8)
                        continue
                # 新画面：稍等淡入/淡出稳定，再用前台预检确认一次。
                self.stop_event.wait(0.35)
                if not is_foreground_window(hwnd):
                    self.stop_event.wait(0.25)
                    continue
                img2, _ = grab_visible_game_window(hwnd)
                if img2 is None or screen_kind(img2) != kind:
                    last_sig = None
                    self.stop_event.wait(0.3)
                    continue
                sig2 = _sig(img2, kind)
                # 真正送 OCR 的才取无遮挡原图；有顶层 HUD 时也不会把 HUD 文字读成剧情。
                canonical, _ = grab_game_window(hwnd)
                if canonical is None:
                    self.stop_event.wait(0.4)
                    continue
                if epoch != self._ocr_epoch:
                    continue
                if screen_kind(canonical) != kind:
                    # 预检可能看到了顶层覆盖物；记住这一帧，避免反复触发重绘。
                    last_kind, last_sig = kind, sig2
                    self.stop_event.wait(0.8)
                    continue
                text = ocr_image(canonical, kind)
                if text and shops.looks_like_buy_menu(text):
                    # 商店买入画面不是剧情对话，不喂给剧情 OCR；只把它当作“可读货架”的开关。
                    with self._ocr_state_lock:
                        if epoch != self._ocr_epoch:
                            continue
                        self.shop_menu = "buy"
                        self._shop_menu_at = time.time()
                    last_kind, last_sig, last_text = kind, sig2, text
                    self.stop_event.wait(0.8)
                    continue
                if text:
                    with self._ocr_state_lock:
                        if epoch != self._ocr_epoch:
                            continue
                        self.shop_menu = None
                        self.story = text
                        self.story_kind = kind
                        self.story_time = time.strftime("%H:%M:%S")
                        self.emit("story", text=text, kind=kind, at=self.story_time)
                    last_kind, last_sig, last_text = kind, sig2, text
                else:
                    # 可能是淡入中的半页：稍后重试；若还失败则记住签名防止死循环刷 OCR
                    last_sig = sig2
                    last_kind = kind
                self.stop_event.wait(0.8)
            except Exception as e:
                if epoch == self._ocr_epoch:
                    self.emit("story_error", message=str(e))
                self.stop_event.wait(1.5)


# --------------------------------------------------------------------------
# 小命令行自检
# --------------------------------------------------------------------------
if __name__ == "__main__":
    if "--status" in sys.argv:
        e = AdvisorEngine()
        e.start()
        t0 = time.time()
        while time.time() - t0 < 12:
            try:
                ev = e.q.get(timeout=0.5)
            except queue.Empty:
                continue
            if ev["type"] == "state":
                print(json.dumps(ev["state"], ensure_ascii=False, indent=1)); break
            print(ev)
        e.stop()
    elif "--ocr" in sys.argv:
        pid = find_game_pid(); hwnd = find_game_window(pid)
        img, rect = grab_game_window(hwnd)
        kind = screen_kind(img)
        print("kind", kind, "rect", rect)
        if kind:
            t0 = time.time()
            print("OCR:", repr(ocr_image(img, kind)))
            print("seconds", round(time.time() - t0, 2))
