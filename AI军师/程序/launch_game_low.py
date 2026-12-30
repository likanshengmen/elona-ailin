"""ElonaPlus 2.30 自动降权启动器。

这台机器上 Administrator 始终以高完整性（管理员）运行，ElonaPlus 2.30
在高完整性下会静默退出。本脚本构造一个受限制的 Low 完整性令牌，再通过
CreateProcessAsUserW 启动游戏，使一键启动不依赖 UAC 或手动降权。
"""

from __future__ import annotations

import ctypes
import datetime
import hashlib
import os
import struct
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GAME_ROOT = ROOT.parent
GAME_EXE = GAME_ROOT / "elonaplus_free.exe"
WORKSPACE = GAME_ROOT.parent
RUNTIME = ROOT / "runtime"
LOG = RUNTIME / "launcher_low.log"


def log(msg: str) -> None:
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def say(msg: str) -> None:
    print(msg, flush=True)
    log(msg)


def game_already_running() -> bool:
    try:
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq elonaplus_free.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            timeout=8,
            creationflags=0x08000000,
        )
        return b"elonaplus_free.exe" in r.stdout.lower()
    except Exception:
        return False


def workspace_sid() -> str:
    digest = hashlib.sha256(str(WORKSPACE).encode("utf-8")).digest()
    a = int.from_bytes(digest[0:4], "little") % (2**30 - 1) + 1
    b = int.from_bytes(digest[4:8], "little") % (2**30 - 1) + 1
    return f"S-1-4-{a}-{b}"


class STARTUPINFO(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def winerr() -> str:
    e = ctypes.get_last_error()
    try:
        return f"WinError {e}: {ctypes.FormatError(e)}"
    except Exception:
        return f"WinError {e}"


def launch_deelevated() -> int:
    if not GAME_EXE.is_file():
        say("ERROR: elonaplus_free.exe not found beside AI军师 folder.")
        return 1
    if game_already_running():
        say("ElonaPlus is already running. No second copy started.")
        return 0

    RUNTIME.mkdir(parents=True, exist_ok=True)
    lowtemp = RUNTIME / "lowtemp"
    lowtemp.mkdir(exist_ok=True)
    # The private temp folder sits inside the workspace, so it inherits the
    # workspace write SID and is writable through the restricted token list.
    os.environ["TEMP"] = str(lowtemp)
    os.environ["TMP"] = str(lowtemp)

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    adv.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
    ]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    adv.ConvertStringSidToSidW.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)
    ]
    adv.ConvertStringSidToSidW.restype = wintypes.BOOL
    adv.CreateRestrictedToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    adv.CreateRestrictedToken.restype = wintypes.BOOL
    adv.GetLengthSid.argtypes = [ctypes.c_void_p]
    adv.GetLengthSid.restype = wintypes.DWORD
    adv.SetTokenInformation.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD
    ]
    adv.SetTokenInformation.restype = wintypes.BOOL
    adv.SetEntriesInAclW.argtypes = [
        wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    adv.SetEntriesInAclW.restype = wintypes.DWORD
    adv.CreateProcessAsUserW.argtypes = [
        wintypes.HANDLE, wintypes.LPCWSTR, wintypes.LPWSTR,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
        ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFO),
        ctypes.POINTER(PROCESS_INFORMATION),
    ]
    adv.CreateProcessAsUserW.restype = wintypes.BOOL

    hTok = wintypes.HANDLE()
    if not adv.OpenProcessToken(k.GetCurrentProcess(), 0xF01FF, ctypes.byref(hTok)):
        say("ERROR: OpenProcessToken failed: " + winerr())
        return 1

    gbuf = ctypes.create_string_buffer(8192)
    needed = wintypes.DWORD()
    if not adv.GetTokenInformation(hTok, 2, gbuf, len(gbuf), ctypes.byref(needed)):
        say("ERROR: GetTokenInformation(TokenGroups) failed: " + winerr())
        return 1
    cnt = int.from_bytes(gbuf.raw[:4], "little")
    logon_ptr = None
    for i in range(cnt):
        off = 8 + i * 16
        ptr = int.from_bytes(gbuf.raw[off:off + 8], "little")
        attr = int.from_bytes(gbuf.raw[off + 8:off + 12], "little")
        if (attr & 0xC0000000) == 0xC0000000:
            logon_ptr = ptr
            break
    if not logon_ptr:
        say("ERROR: logon SID not found in current token.")
        return 1

    world = ctypes.c_void_p()
    ws = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW("S-1-1-0", ctypes.byref(world)):
        say("ERROR: ConvertStringSidToSidW(Everyone) failed: " + winerr())
        return 1
    ws_text = workspace_sid()
    if not adv.ConvertStringSidToSidW(ws_text, ctypes.byref(ws)):
        say("ERROR: ConvertStringSidToSidW(workspace) failed: " + winerr())
        return 1
    log(f"workspace write SID = {ws_text}")

    # Restricting SIDs: logon SID (desktop access), Everyone (keep-alive),
    # workspace write SID (write access inside this workspace).
    ra = ctypes.create_string_buffer(48)
    struct.pack_into("<Q", ra, 0, logon_ptr)
    struct.pack_into("<Q", ra, 16, world.value)
    struct.pack_into("<Q", ra, 32, ws.value)
    hR = wintypes.HANDLE()
    # 9 = DISABLE_MAX_PRIVILEGE | WRITE_RESTRICTED
    if not adv.CreateRestrictedToken(
        hTok, 9, 0, None, 0, None, 3, ra, ctypes.byref(hR)
    ):
        say("ERROR: CreateRestrictedToken failed: " + winerr())
        return 1

    # Lower the new token to Low Mandatory Level (S-1-16-4096).
    class SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    class TOKEN_MANDATORY_LABEL(ctypes.Structure):
        _fields_ = [("Label", SID_AND_ATTRIBUTES)]

    lbl = ctypes.c_void_p()
    if not adv.ConvertStringSidToSidW("S-1-16-4096", ctypes.byref(lbl)):
        say("ERROR: ConvertStringSidToSidW(Low) failed: " + winerr())
        return 1
    tml = TOKEN_MANDATORY_LABEL()
    tml.Label.Sid = lbl
    tml.Label.Attributes = 0x20  # SE_GROUP_INTEGRITY
    sz = ctypes.sizeof(tml) + adv.GetLengthSid(lbl)
    if not adv.SetTokenInformation(hR, 25, ctypes.byref(tml), sz):
        say("ERROR: SetTokenInformation(IntegrityLevel) failed: " + winerr())
        return 1

    # Extend the token's default DACL with a FullAccess ACE for the workspace
    # write SID, so objects created by the child (pipes/files) remain writable.
    need = wintypes.DWORD()
    adv.GetTokenInformation(hR, 6, None, 0, ctypes.byref(need))
    if need.value == 0:
        say("ERROR: could not query TokenDefaultDacl.")
        return 1
    daclbuf = ctypes.create_string_buffer(need.value)
    if not adv.GetTokenInformation(hR, 6, daclbuf, need.value, ctypes.byref(need)):
        say("ERROR: GetTokenInformation(TokenDefaultDacl) failed: " + winerr())
        return 1
    cur_dacl = int.from_bytes(daclbuf.raw[:8], "little")
    entry = ctypes.create_string_buffer(48)
    struct.pack_into("<III", entry, 0, 0x001F01FF, 1, 0)  # FILE_ALL_ACCESS, GRANT_ACCESS
    struct.pack_into("<III", entry, 24, 0, 0, 0)  # form/type/etc.
    struct.pack_into("<Q", entry, 40, ws.value)
    newd = ctypes.c_void_p()
    rc = adv.SetEntriesInAclW(1, entry, cur_dacl, ctypes.byref(newd))
    if rc != 0:
        say(f"ERROR: SetEntriesInAclW failed: {rc}")
        return 1
    info = ctypes.create_string_buffer(8)
    struct.pack_into("<Q", info, 0, newd.value or 0)
    if not adv.SetTokenInformation(hR, 6, info, 8):
        say("ERROR: SetTokenInformation(DefaultDacl) failed: " + winerr())
        return 1

    si = STARTUPINFO()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = "winsta0\\default"
    si.dwFlags = 1  # STARTF_USESHOWWINDOW
    si.wShowWindow = 1  # SW_SHOWNORMAL
    pi = PROCESS_INFORMATION()
    exe = str(GAME_EXE)
    cmd = ctypes.create_unicode_buffer('"' + exe + '"')
    if not adv.CreateProcessAsUserW(
        hR, exe, cmd, None, None, False, 0, None, str(GAME_ROOT),
        ctypes.byref(si), ctypes.byref(pi),
    ):
        say("ERROR: CreateProcessAsUserW failed: " + winerr())
        return 1

    # It should stay alive; an elevated ElonaPlus exits within ~4 seconds.
    k.WaitForSingleObject(pi.hProcess, 1500)
    code = wintypes.DWORD()
    k.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    if code.value != 259:  # STILL_ACTIVE
        say(f"ERROR: game exited immediately (exit code {code.value}).")
        log("It was launched under the restricted Low-integrity token but exited early.")
        return 1
    say(f"OK: ElonaPlus launched de-elevated (Low integrity, PID {pi.dwProcessId}).")
    say("The title screen normally appears after about 20 seconds. Please wait.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(launch_deelevated())
    except Exception as exc:
        say(f"ERROR: unexpected exception: {exc!r}")
        raise
