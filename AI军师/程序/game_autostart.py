# -*- coding: utf-8 -*-
"""后台启动器的自维护（不需要用户在 Windows 里手动设置任务计划）。

职责：
- 确保 watch_game.pyw 正在本机后台值班；
- 注册一个仅当前用户的计划任务：登录即起，且每分钟检查一次。
  watcher 自带单实例互斥量，所以重复启动只会立刻退出，不会叠加进程。
- 应用目录被移动后，下一次手动打开军师会调用这里，用新路径重写任务。

注意：这个模块只维护界面上的“游戏启动后自动打开军师”所需的 watcher；
设置里关掉该开关时，watcher 仍在，但 watch_game 会读取配置而不再拉起军师。
"""
from __future__ import annotations

import ctypes
import datetime
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from xml.sax.saxutils import escape as _xml_escape

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = ROOT / "runtime"
WATCHER_SCRIPT = HERE / "watch_game.pyw"
TASK_NAME = "ElonaAdvisorGameWatcher"
MUTEX_WATCH = "Local\\ElonaAdvisorWatch"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DETACHED_PROCESS = getattr(subprocess, "DETACHED_PROCESS", 0)


def _log(text):
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with open(RUNTIME / "watcher_install.log", "a", encoding="utf-8") as f:
            f.write(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S ") + str(text) + "\n")
    except OSError:
        pass


def _pythonw():
    """优先 pythonw（无控制台）；若当前不是 CPython 安装目录，退回当前解释器。"""
    p = Path(sys.executable).resolve()
    w = p.with_name("pythonw.exe")
    return str(w if w.is_file() else p)


def watcher_running():
    """是否有 watcher 正在同一个 Windows 会话里值班。"""
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        k.OpenMutexW.restype = ctypes.c_void_p
        h = k.OpenMutexW(0x00100000, 0, MUTEX_WATCH)  # SYNCHRONIZE
        if h:
            k.CloseHandle(h)
            return True
    except Exception:
        pass
    return False


def _start_watcher():
    if watcher_running():
        return False
    if not WATCHER_SCRIPT.is_file():
        return False
    try:
        subprocess.Popen(
            [_pythonw(), str(WATCHER_SCRIPT)],
            cwd=str(HERE),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW | DETACHED_PROCESS,
            close_fds=True,
        )
    except OSError as exc:
        _log("start watcher error: %r" % (exc,))
        return False
    # 给新进程一点时间拿到互斥量，避免紧接着的任务检查又启动一个。
    for _ in range(15):
        if watcher_running():
            return True
        time.sleep(0.1)
    return watcher_running()


def ensure_watcher_running():
    """确保后台值班器在运行；已有则原样返回 True。"""
    try:
        return bool(watcher_running() or _start_watcher())
    except Exception as exc:
        _log("ensure_watcher_running error: %r" % (exc,))
        return False


def _current_user():
    domain = os.environ.get("USERDOMAIN") or ""
    user = os.environ.get("USERNAME") or ""
    return (domain + "\\" + user) if domain else user


def build_task_xml(python_exe=None, watcher_script=None, user=None, now=None):
    """生成仅当前用户、登录触发且每分钟自愈的任务 XML。"""
    python_exe = str(Path(python_exe) if python_exe else Path(_pythonw()))
    watcher_script = str(Path(watcher_script) if watcher_script else WATCHER_SCRIPT)
    user = str(user if user is not None else _current_user())
    start = (now or datetime.datetime.now()).replace(microsecond=0) - datetime.timedelta(minutes=1)
    start_boundary = start.isoformat()
    command = _xml_escape(python_exe)
    arguments = _xml_escape('"' + watcher_script + '"')
    working = _xml_escape(str(HERE))
    uid = _xml_escape(user)
    return (
        '<?xml version="1.0" encoding="UTF-16"?>\n'
        '<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">\n'
        '  <RegistrationInfo>\n'
        '    <Author>ElonaPlus AI</Author>\n'
        '    <Description>ElonaPlus AI 军师的后台随游戏启动器（仅当前用户，单实例）。</Description>\n'
        '  </RegistrationInfo>\n'
        '  <Triggers>\n'
        '    <LogonTrigger>\n'
        '      <Enabled>true</Enabled>\n'
        f'      <UserId>{uid}</UserId>\n'
        '      <Delay>PT5S</Delay>\n'
        '    </LogonTrigger>\n'
        '    <TimeTrigger>\n'
        '      <Repetition>\n'
        '        <Interval>PT1M</Interval>\n'
        '        <StopAtDurationEnd>false</StopAtDurationEnd>\n'
        '      </Repetition>\n'
        f'      <StartBoundary>{start_boundary}</StartBoundary>\n'
        '      <Enabled>true</Enabled>\n'
        '    </TimeTrigger>\n'
        '  </Triggers>\n'
        '  <Principals>\n'
        '    <Principal id="Author">\n'
        f'      <UserId>{uid}</UserId>\n'
        '      <LogonType>InteractiveToken</LogonType>\n'
        '      <RunLevel>LeastPrivilege</RunLevel>\n'
        '    </Principal>\n'
        '  </Principals>\n'
        '  <Settings>\n'
        '    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>\n'
        '    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>\n'
        '    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>\n'
        '    <AllowHardTerminate>true</AllowHardTerminate>\n'
        '    <StartWhenAvailable>true</StartWhenAvailable>\n'
        '    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>\n'
        '    <AllowStartOnDemand>true</AllowStartOnDemand>\n'
        '    <Enabled>true</Enabled>\n'
        '    <Hidden>false</Hidden>\n'
        '    <RunOnlyIfIdle>false</RunOnlyIfIdle>\n'
        '    <WakeToRun>false</WakeToRun>\n'
        '    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>\n'
        '    <Priority>7</Priority>\n'
        '    <RestartOnFailure>\n'
        '      <Interval>PT1M</Interval>\n'
        '      <Count>999</Count>\n'
        '    </RestartOnFailure>\n'
        '  </Settings>\n'
        '  <Actions Context="Author">\n'
        '    <Exec>\n'
        f'      <Command>{command}</Command>\n'
        f'      <Arguments>{arguments}</Arguments>\n'
        f'      <WorkingDirectory>{working}</WorkingDirectory>\n'
        '    </Exec>\n'
        '  </Actions>\n'
        '</Task>\n'
    )


def ensure_login_task(runner=None):
    """安装/更新当前用户的后台自愈任务；返回 (ok, 输出文字)。"""
    runner = runner or subprocess.run
    xml_path = Path(tempfile.gettempdir()) / "elona_advisor_game_watcher.xml"
    try:
        xml_path.write_text(build_task_xml(), encoding="utf-16")
        proc = runner(
            ["schtasks.exe", "/Create", "/TN", TASK_NAME, "/XML", str(xml_path), "/F"],
            capture_output=True,
            timeout=20,
            creationflags=CREATE_NO_WINDOW,
        )
        out = (proc.stdout or b"") + (proc.stderr or b"")
        if isinstance(out, bytes):
            out = out.decode("mbcs", errors="replace")
        ok = getattr(proc, "returncode", 1) == 0
        if not ok:
            _log("register login task failed: " + str(out)[-500:])
        return ok, out
    except Exception as exc:
        _log("register login task exception: %r" % (exc,))
        return False, str(exc)


def ensure_background_autostart():
    """应用启动/保存设置后统一调用：后台有值班器，系统登录有自愈任务。"""
    running = ensure_watcher_running()
    ok, _ = ensure_login_task()
    return {"watcher": bool(running), "task": bool(ok)}
