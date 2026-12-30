# -*- coding: utf-8 -*-
"""艾琳独立桌宠的本机管家：一次配对、之后自动连接，并可真正启停桌宠。

只用标准库。令牌只在本模块的内存与用户自己的配置文件中流转，不写日志，
不出现在返回给界面的状态里；桌宠的 HTTP 接口仍只走 live2d_link 的环回安全传输。
"""
from __future__ import annotations

import os
import subprocess
import threading
import time
from pathlib import Path

import live2d_link


PET_DIR_NAME = "艾琳桌宠"
PET_EXE_NAME = "ailin-pet.exe"
START_TIMEOUT = 18.0
STOP_TIMEOUT = 6.0
POLL_INTERVAL = 0.25


def _error(code, message):
    return {"ok": False, "error": {"code": str(code), "message": str(message)}}


def _error_text(result):
    err = result.get("error") if isinstance(result, dict) else None
    if isinstance(err, dict):
        return live2d_link.describe_error(result)
    return "未知错误"


def read_pet_credentials(exe):
    """读取桌宠自己生成的本机令牌（配对用）。不写、不打印、不返回路径。"""
    try:
        data_path = Path(exe).resolve().parent / "data" / "config.json"
        import json
        with open(data_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        token = data.get("token")
        port = data.get("port")
        if live2d_link.token_problem(token):
            return None
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            return None
        return {"base_url": "http://127.0.0.1:%d" % port, "token": token.strip()}
    except (OSError, ValueError, TypeError, AttributeError):
        return None


class LocalPetManager:
    """线程安全地读取/启动/配对/停止本机桌宠。方法可在后台线程调用。"""

    def __init__(self, project_root=None, popen=None, link_factory=None,
                 clock=time.monotonic, sleep=time.sleep,
                 start_timeout=START_TIMEOUT, stop_timeout=STOP_TIMEOUT,
                 poll_interval=POLL_INTERVAL):
        self.project_root = (Path(project_root) if project_root is not None
                             else Path(__file__).resolve().parents[3])
        self.pet_root = self.project_root / PET_DIR_NAME
        self._popen = popen or subprocess.Popen
        self._link_factory = link_factory or live2d_link.Live2DLink
        self._clock = clock
        self._sleep = sleep
        self.start_timeout = float(start_timeout)
        self.stop_timeout = float(stop_timeout)
        self.poll_interval = float(poll_interval)
        self._lock = threading.RLock()
        self._last_pid = None

    # --------------------------------------------------------------- discovery
    @staticmethod
    def _file(value):
        if not isinstance(value, (str, os.PathLike)):
            return None
        try:
            path = Path(value)
            return path.resolve() if path.is_file() else None
        except OSError:
            return None

    def discover_executable(self, config=None):
        """显式配对路径 → 环境变量 → 工作区里的便携版，返回可执行文件。"""
        candidates = []
        if isinstance(config, dict):
            candidates.append(config.get("pet_exe"))
        candidates.append(os.environ.get("AILIN_PET_EXE"))
        for item in candidates:
            found = self._file(item)
            if found is not None and found.name.lower() == PET_EXE_NAME:
                return found
        patterns = (
            "release-fixed/艾琳桌宠-*/ailin-pet.exe",
            "release/艾琳桌宠-*/ailin-pet.exe",
            "release-*/艾琳桌宠-*/ailin-pet.exe",
        )
        seen = set()
        for pattern in patterns:
            try:
                matches = sorted(self.pet_root.glob(pattern))
            except OSError:
                matches = []
            for path in matches:
                found = self._file(path)
                if found is not None and found not in seen:
                    seen.add(found)
                    return found
        return None

    # ---------------------------------------------------------------- transport
    @staticmethod
    def _candidate_configurations(config, credentials, exe):
        out = []
        base = live2d_link.normalize_config(config)
        saved = dict(base)
        saved["enabled"] = True
        if exe is not None:
            saved["pet_exe"] = str(exe)
        if saved.get("token"):
            out.append(saved)
        if credentials:
            fresh = dict(saved)
            fresh["base_url"] = credentials["base_url"]
            fresh["token"] = credentials["token"]
            if not any((c.get("base_url"), c.get("token")) ==
                       (fresh.get("base_url"), fresh.get("token")) for c in out):
                out.append(fresh)
        return out

    def _info(self, cfg):
        try:
            return self._link_factory(cfg).info()
        except Exception:
            return _error("offline", "无法连接本机 Live2D 桌宠。")

    # -------------------------------------------------------------- start/pair
    def _launch(self, exe):
        # 从 DSH/编辑器等 Electron 系宿主启动时，环境里可能残留
        # ELECTRON_RUN_AS_NODE=1。原样继承会让 ailin-pet.exe 变成 Node
        # 控制台程序并立即退出，这里只为桌宠子进程清掉该开关。
        child_env = os.environ.copy()
        child_env.pop("ELECTRON_RUN_AS_NODE", None)
        kwargs = {
            "cwd": str(exe.parent), "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
            "close_fds": True, "env": child_env,
        }
        if os.name == "nt":
            # 独立进程：关闭军师窗口不会连带关掉桌宠。
            kwargs["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0)
                                       | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        args = [str(exe)]
        if os.name == "nt":
            # 与桌面快捷方式、启动脚本保持一致：本机部分受限账户/管理员
            # 环境下 Electron 需要关闭 Chromium 沙箱才能稳定启动。
            args.append("--no-sandbox")
        proc = self._popen(args, **kwargs)
        with self._lock:
            self._last_pid = getattr(proc, "pid", None)
        return proc

    def start_or_pair(self, config):
        """已配对直接连；离线就启动已记住的桌宠并自动配对，成功才返回启用配置。"""
        cfg = live2d_link.normalize_config(config)
        exe = self.discover_executable(cfg)
        with self._lock:
            # 保存过令牌就先用它直接连，无需经过启动或再次读写令牌文件。
            if cfg.get("token"):
                saved = dict(cfg)
                saved["enabled"] = True
                if exe is not None:
                    saved["pet_exe"] = str(exe)
                info = self._info(saved)
                if info.get("ok"):
                    paired = live2d_link.normalize_config(saved)
                    return {"ok": True, "config": paired, "started": False}
            if exe is None:
                return _error("pet_missing",
                              "找不到艾琳桌宠。请确认桌宠便携目录在军师旁边，再点开关重试。")
            try:
                self._launch(exe)
            except (OSError, ValueError) as error:
                return _error("launch_failed", "启动艾琳桌宠失败：" + str(error)[:160])

            deadline = self._clock() + max(0.0, self.start_timeout)
            last = None
            while True:
                credentials = read_pet_credentials(exe)
                if credentials is not None:
                    fresh = dict(cfg)
                    fresh.update(enabled=True, pet_exe=str(exe), **credentials)
                    fresh = live2d_link.normalize_config(fresh)
                    last = self._info(fresh)
                    if last.get("ok"):
                        return {"ok": True, "config": fresh, "started": True}
                else:
                    last = _error("pairing", "桌宠正在生成本机令牌。")
                if self._clock() >= deadline:
                    break
                self._sleep(self.poll_interval)
            return _error("pet_start_failed",
                          "桌宠未能在预期时间内就绪（%s）。请先手动打开艾琳桌宠，再点开关重试。"
                          % _error_text(last))

    # -------------------------------------------------------------- stop/close
    def _alive(self, candidates):
        for cfg in candidates:
            info = self._info(cfg)
            if info.get("ok"):
                return True
            code = ((info.get("error") or {}).get("code") if isinstance(info, dict) else "")
            # Electron 收到退出回执后会先停止事件循环，监听 socket 可能短暂
            # 仍接受连接却不再回包。此时代码是 timeout，不能单凭它就判定
            # 进程还活着；下面再用操作系统进程表做交叉确认。
            if code == "timeout":
                continue
            # 401/403/500 表示进程还在答话；连接拒绝才说明 API 已不可达。
            if code not in ("offline", "no_token", "invalid_token", "invalid_endpoint",
                            "disabled"):
                return True
        return self._process_running()

    def _process_running(self):
        """只读查询：是否还有 ailin-pet.exe。无法确认时保守地视为仍在运行。"""
        if os.name != "nt":
            return False
        tasklist = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tasklist.exe"
        try:
            done = subprocess.run(
                [str(tasklist), "/FI", "IMAGENAME eq " + PET_EXE_NAME,
                 "/FO", "CSV", "/NH"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=2, check=False)
            return PET_EXE_NAME.encode("ascii") in (done.stdout or b"").lower()
        except (OSError, subprocess.SubprocessError):
            return True

    def _wait_offline(self, candidates, timeout):
        deadline = self._clock() + max(0.0, float(timeout))
        while True:
            if not self._alive(candidates):
                return True
            if self._clock() >= deadline:
                return False
            self._sleep(self.poll_interval)

    @staticmethod
    def _terminate(exe):
        if os.name != "nt" or exe is None or exe.name.lower() != PET_EXE_NAME:
            return False
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run(
                [str(taskkill), "/IM", exe.name, "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                timeout=6, check=False)
            return True
        except (OSError, subprocess.SubprocessError):
            return False

    def stop(self, config):
        """先走鉴权的 /v1/shutdown；旧版/无响应时仅对本机已识别的桌宠做进程兜底。"""
        exe = self.discover_executable(config)
        credentials = read_pet_credentials(exe) if exe is not None else None
        candidates = self._candidate_configurations(config, credentials, exe)
        with self._lock:
            if not candidates:
                if exe is None:
                    return {"ok": True, "method": "already_stopped"}
            api_accepted = False
            for cfg in candidates:
                try:
                    res = self._link_factory(cfg).shutdown()
                except Exception:
                    res = _error("offline", "无法联系本机 Live2D 桌宠。")
                if res.get("ok"):
                    api_accepted = True
                    break
            if api_accepted and self._wait_offline(candidates, self.stop_timeout):
                return {"ok": True, "method": "api"}
            if not self._alive(candidates):
                return {"ok": True, "method": "already_stopped"}
            # 兼容没有 /v1/shutdown 的旧桌宠，或者 Windows 卡住了正常退出。
            self._terminate(exe)
            if self._wait_offline(candidates, self.stop_timeout):
                return {"ok": True, "method": "process"}
            return _error("pet_stop_failed",
                          "桌宠没有响应关闭请求。请稍等一两秒再点一次开关，或从桌宠托盘退出。")
