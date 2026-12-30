# -*- coding: utf-8 -*-
"""衣物小图标的导入、校验与读取。

衣服图标只是衣柜里的装饰识别图，不参与任何数值计算。最终统一保存成
32×32 的透明底 RGBA PNG，文件名由程序生成，配置里只记文件名，不记
用户选择的原始路径。本模块只在真正处理图片时才导入 Pillow。
"""
from pathlib import Path
import hashlib
import io
import re


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ICON_DIR = ROOT / "素材" / "衣物图标"
ICON_SIZE = 32
MAX_SOURCE_BYTES = 5 * 1024 * 1024
MAX_SOURCE_SIDE = 2048
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
_ICON_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}\.png$")
_STEM = re.compile(r"[^A-Za-z0-9_-]+")


def normalize_icon_name(value):
    """只接受程序生成的纯文件名；路径、空名和不认识的扩展名都拒绝。"""
    if not isinstance(value, str):
        return None
    name = value.strip()
    if not name or not _ICON_NAME.fullmatch(name):
        return None
    return name


def icon_path(name, icon_dir=None):
    """返回项目图标目录内的路径；非法名称返回 None，不跟随用户路径。"""
    clean = normalize_icon_name(name)
    if not clean:
        return None
    base = Path(icon_dir) if icon_dir is not None else ICON_DIR
    return base / clean


def prepare_icon(source, item_id, icon_dir=None):
    """把一张图处理成 32×32 透明底 PNG 字节，但不落盘。

    返回 {"ok": True, "filename", "bytes", "message"}，失败时只有
    ok False 和给人看的 message；原始路径和异常细节不会回显到聊天或日志。
    """
    suffix = Path(str(source or "")).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        return {"ok": False, "message": "图标只支持 PNG/JPG/WEBP/GIF/BMP 图片。"}
    src = Path(str(source or ""))
    try:
        if not src.is_file():
            return {"ok": False, "message": "找不到选择的图标文件，请重新选择。"}
        if src.stat().st_size > MAX_SOURCE_BYTES:
            return {"ok": False, "message": "图标文件太大了；请选择小图（建议直接用 32×32 PNG）。"}
    except OSError:
        return {"ok": False, "message": "图标文件读不出来，请换一张图片。"}
    try:
        from PIL import Image
    except Exception:
        return {"ok": False, "message": "当前环境不能处理图片，暂未导入图标。"}
    try:
        with Image.open(src) as img:
            if img.width > MAX_SOURCE_SIDE or img.height > MAX_SOURCE_SIDE:
                return {"ok": False, "message": "图标尺寸太大了（最长边不能超过 2048 像素）。"}
            img.seek(0)
            rgba = img.convert("RGBA")
            if rgba.size != (ICON_SIZE, ICON_SIZE):
                # 不裁切内容：等比缩到框内，居中，四周空出的部分保持透明。
                shrunk = rgba.copy()
                shrunk.thumbnail((ICON_SIZE, ICON_SIZE), Image.Resampling.LANCZOS)
                canvas = Image.new("RGBA", (ICON_SIZE, ICON_SIZE), (0, 0, 0, 0))
                left = (ICON_SIZE - shrunk.width) // 2
                top = (ICON_SIZE - shrunk.height) // 2
                canvas.alpha_composite(shrunk, (left, top))
                rgba = canvas
            out = io.BytesIO()
            rgba.save(out, format="PNG", optimize=True)
            data = out.getvalue()
    except Exception:
        return {"ok": False, "message": "这张图片无法识别或已经损坏，请换一张透明底 PNG。"}
    raw_id = str(item_id or "item")
    stem = _STEM.sub("_", raw_id).strip("_-")[:48]
    if not stem or re.search(r"[^A-Za-z0-9_-]", raw_id):
        stem = (stem + "_" if stem else "item_") + hashlib.sha1(raw_id.encode("utf-8")).hexdigest()[:10]
    filename = stem + ".png"
    # 确认最终会落在图标目录内；路径由我们生成，不采用源文件名。
    if icon_path(filename, icon_dir) is None:
        return {"ok": False, "message": "图标的内部名称不合法，未导入。"}
    return {"ok": True, "filename": filename, "bytes": data,
            "message": "图标已处理为 32×32 透明底 PNG。"}


def load_icon(name, icon_dir=None):
    """读取项目内图标为 RGBA 图像；不存在、损坏或路径不合法时返回 None。"""
    path = icon_path(name, icon_dir)
    if path is None:
        return None
    try:
        from PIL import Image
        with Image.open(path) as img:
            if img.width != ICON_SIZE or img.height != ICON_SIZE:
                return None
            return img.convert("RGBA").copy()
    except Exception:
        return None


__all__ = ["ICON_DIR", "ICON_SIZE", "normalize_icon_name", "icon_path",
           "prepare_icon", "load_icon"]
