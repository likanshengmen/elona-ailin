"""艾琳军师的后台启动器（开机启动用）。

登录后安静地待在后台：发现 ElonaPlus 2.30 正在运行，就打开 elona_advisor.pyw。
它不会改游戏文件，也不注入进程；军师窗口已经在运行时不会重复打开。
"""

from __future__ import annotations

import ctypes
import datetime
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = ROOT / "runtime"
LOG = RUNTIME / "watcher.log"
APP = HERE / "elona_advisor.pyw"
CONFIG = ROOT / "配置" / "advisor_config.json"
GAME_EXE = "elonaplus_free.exe"
MUTEX_UI = "Local\\ElonaAdvisorUI"
MUTEX_WATCH = "Local\\ElonaAdvisorWatch"
HUD_ROOT = ROOT.parent.parent / "Elona鼠标中转层"
HUD_ENTRY = HUD_ROOT / "hud.py"
HUD_PYTHON = HUD_ROOT / ".venv" / "Scripts" / "pythonw.exe"
HUD_MUTEX = "Local\\AilinElonaDockedHud_v3"

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_uint32, ctypes.c_uint32]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32FirstW.restype = ctypes.c_int
kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(PROCESSENTRY32W)]
kernel32.Process32NextW.restype = ctypes.c_int
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.restype = ctypes.c_int


def auto_open_enabled(config_path=None) -> bool:
    """读取设置“游戏启动后自动打开军师”；旧/坏配置按原有行为默认开启。"""
    path = Path(config_path) if config_path is not None else CONFIG
    try:
        with open(path, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        value = cfg.get("auto_open_with_game", True)
    except (OSError, ValueError, AttributeError):
        return True
    if isinstance(value, str):
        value = value.strip().lower() not in ("0", "false", "no", "off", "")
    return bool(value)


def should_open_advisor(game_on: bool, advisor_open: bool, auto_enabled: bool) -> bool:
    """启动判定单独写出来，设置关闭时绝不再自动拉起军师。"""
    return bool(game_on and not advisor_open and auto_enabled)


def should_open_hud(game_on: bool, hud_open: bool) -> bool:
    """同一局游戏只自动开一次 HUD；HUD 自己要负责在游戏进程退出后收尾。"""
    return bool(game_on and not hud_open)


def launch_hud() -> bool:
    """用中转层自己的虚拟环境静默启动新版快捷键 HUD。不等待它退出。"""
    if not HUD_ENTRY.is_file() or not HUD_PYTHON.is_file():
        log_line("HUD files not found; skip auto launch")
        return False
    flags = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
    subprocess.Popen(
        [str(HUD_PYTHON), "-X", "utf8", str(HUD_ENTRY), "--from-watcher"],
        cwd=str(HUD_ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )
    return True


def log_line(text: str) -> None:
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
    except OSError:
        pass


def game_running() -> bool:
    snap = kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    if not snap or snap == ctypes.c_void_p(-1).value:
        return False
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(pe)
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                if pe.szExeFile.lower() == GAME_EXE:
                    return True
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return False


def mutex_held(name: str) -> bool:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
    k.OpenMutexW.restype = ctypes.c_void_p
    h = k.OpenMutexW(0x00100000, 0, name)  # SYNCHRONIZE
    if h:
        k.CloseHandle(h)
        return True
    return False


def main() -> None:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    k.CreateMutexW.restype = ctypes.c_void_p
    watch_mutex = k.CreateMutexW(None, False, MUTEX_WATCH)
    if not watch_mutex or ctypes.get_last_error() == 183:
        return  # 已经有一个启动器在值班

    log_line("watcher started")
    pyw = Path(sys.executable).with_name("pythonw.exe")
    if not pyw.exists():
        pyw = Path(sys.executable)
    hud_handled_for_game = False
    next_hud_attempt = 0.0
    while True:
        try:
            game_on = game_running()
            if should_open_advisor(game_on, mutex_held(MUTEX_UI), auto_open_enabled()):
                flags = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
                subprocess.Popen(
                    [str(pyw), str(APP)],
                    cwd=str(HERE),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=flags,
                    close_fds=True,
                )
                log_line("game found; advisor window launched")
                time.sleep(3)
            # 快捷键 HUD：游戏每次启动只自动拉起一次。
            # 用户主动从托盘退出 HUD 后不反复骚扰，等下一次游戏启动再自动打开。
            if not game_on:
                hud_handled_for_game = False
            elif not hud_handled_for_game:
                if mutex_held(HUD_MUTEX):
                    hud_handled_for_game = True
                elif time.monotonic() >= next_hud_attempt:
                    next_hud_attempt = time.monotonic() + 5.0
                    if launch_hud():
                        hud_handled_for_game = True
                        log_line("game found; key HUD launched")
            time.sleep(1.0)
        except Exception as e:  # 启动器永不因为一次失败而退出
            log_line("watcher error: " + repr(e))
            time.sleep(2.0)


if __name__ == "__main__":
    main()
