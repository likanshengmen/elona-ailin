# -*- coding: utf-8 -*-
"""字体方案。

正文用思源黑体（同源字族名可能是 Source Han Sans SC / Noto Sans SC），
标题与展示字用鸿蒙黑体（HarmonyOS Sans SC）。机器上缺哪个就逐级回退，
最后退回系统自带的微软雅黑，保证界面永远能正常显示。
"""

import tkinter as tk
from tkinter import font as tkfont

FALLBACK = "Microsoft YaHei UI"
FONT = FALLBACK        # 正文
FONT_T = FALLBACK      # 标题 / 展示

BODY_CANDIDATES = ("思源黑体 CN Medium", "思源黑体 Medium",
                   "Source Han Sans SC Medium", "Noto Sans SC Medium",
                   "思源黑体 CN", "思源黑体", "Source Han Sans SC",
                   "Source Han Sans CN", "Noto Sans SC", "Noto Sans CJK SC")
DISPLAY_CANDIDATES = ("鸿蒙黑体", "HarmonyOS Sans SC", "HarmonyOS Sans",
                      "HarmonyOS_Sans_SC")


def _pick(families, candidates, fallback):
    for name in candidates:
        if name in families:
            return name
    return fallback


def resolve(root=None):
    """读出本机可用字族，确定正文/标题两款字体；返回 (正文, 标题)。"""
    global FONT, FONT_T
    try:
        if root is None:
            root = tk._default_root
        fams = set(tkfont.families(root))
    except Exception:
        return FONT, FONT_T
    if not fams:
        return FONT, FONT_T
    FONT = _pick(fams, BODY_CANDIDATES, FALLBACK)
    FONT_T = _pick(fams, DISPLAY_CANDIDATES, FALLBACK)
    return FONT, FONT_T


# 思源黑体（Noto 同源）在小字号下笔画比雅黑细，直接按 1:1 点值渲染会发虚。
# 把 Tk 的「点→像素」系数抬高一点，等同整界面字号 +10%，笔画就能压住像素格。
FONT_ZOOM = 1.10


def zoom(root, factor=None):
    """放大 Tk 的字号换算系数；失败时保持原样，不影响启动。"""
    try:
        cur = float(root.tk.call("tk", "scaling"))
        root.tk.call("tk", "scaling", cur * (factor or FONT_ZOOM))
        return float(cur * (factor or FONT_ZOOM))
    except Exception:
        return None


def geom(root, w, h):
    """按当前字号缩放系数换算对话框尺寸，字变大时窗口一起放大。"""
    try:
        k = float(root.tk.call("tk", "scaling")) / (96.0 / 72.0)
    except Exception:
        k = 1.0
    if not (0.5 < k < 4.0):
        k = 1.0
    return "%dx%d" % (int(round(w * k)), int(round(h * k)))
