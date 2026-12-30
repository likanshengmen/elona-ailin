# -*- coding: utf-8 -*-
"""艾琳的本地日语语音播放服务。

- 重活在同级 voice_tts_worker.py 子进程里做（v5turbo + DeepFish 声线，GPU）。
- 这个模块只写 runtime/voice_cache/*.wav，不碰存档、记忆或配置；
- 语音是异步的：合成期间窗口和文字回答照常工作。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import ai_config


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT_RUNTIME_PYTHON = Path(r"D:\ai\tts\GPT-SoVITS-v2pro-20250604-nvidia50\runtime\python.exe")
DEFAULT_BASE = Path(r"D:\ai\tts\GPT-SoVITS")
DEFAULT_REF = HERE / "voice_assets" / "deepfish_ja_ref.wav"
WORKER_SCRIPT = HERE / "voice_tts_worker.py"
CACHE_DIR = ROOT / "runtime" / "voice_cache"
VOICE_TAG = "deepfish-v5turbo-ja"

ZH_MARK_RE = re.compile(r"\[\[\s*ZH\s*\]\]", re.IGNORECASE)
_ACTION_RE = re.compile(r"\{[^{}\n]*\}|｛[^｛｝\n]*｝")
_BRACKET_RE = re.compile(r"\[\[[^\[\]\n]*\]\]|\[[^\[\]\n]{1,30}\]")


def clean_for_speech(text):
    """把给屏幕看的文字改成只该朗读的口语正文：去动作、标记、Markdown 符号。"""
    t = str(text or "")
    t = ZH_MARK_RE.split(t, maxsplit=1)[0]
    t = re.sub(r"```.*?```", " ", t, flags=re.DOTALL)
    t = _BRACKET_RE.sub(" ", t)
    t = _ACTION_RE.sub("。", t)
    t = re.sub(r"`([^`\n]*)`", r"\1", t)
    t = t.replace("**", "").replace("__", "").replace("~~", "")
    t = re.sub(r"^\s*#{1,6}\s*", "", t, flags=re.MULTILINE)
    t = re.sub(r"^\s*(?:[-*•]\s+)", "", t, flags=re.MULTILINE)
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    t = " ".join(lines)
    t = re.sub(r"[ \t\u3000]+", " ", t)
    t = re.sub(r"\s+([、。，！？!?…」』）])", r"\1", t)
    t = t.strip()
    if not re.search(r"[0-9A-Za-z\u3040-\u30ff\u3400-\u9fff]", t):
        return ""
    return t


def cache_key(text, speed, voice_tag=VOICE_TAG):
    payload = json.dumps(
        {"v": 1, "voice": voice_tag, "speed": round(float(speed), 3), "text": str(text)},
        ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


class VoiceSpeaker:
    """后台常驻语音合成器；notify(event_dict) 会被工作线程调用（主程序只往 ui_q 投递）。"""

    def __init__(self, config, notify=None, cache_dir=None, python_exe=None,
                 worker_script=None, base_dir=None, ref_audio=None, log_path=None):
        self.config = config if isinstance(config, dict) else {}
        self.notify = notify or (lambda _ev: None)
        self.cache_dir = Path(cache_dir) if cache_dir else CACHE_DIR
        self.python_exe = Path(python_exe) if python_exe else DEFAULT_RUNTIME_PYTHON
        self.worker_script = Path(worker_script) if worker_script else WORKER_SCRIPT
        self.base_dir = Path(base_dir) if base_dir else DEFAULT_BASE
        self.ref_audio = Path(ref_audio) if ref_audio else DEFAULT_REF
        self.log_path = Path(log_path) if log_path else (ROOT / "runtime" / "voice_tts_worker.log")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._cv = threading.Condition()
        self._pending = None
        self._seq = 0
        self._shutdown = False
        self._proc = None
        self._stderr_fh = None
        # 预热只发一次；真实朗读成功或人工打断时不能把正在说的句子挤掉。
        self._warmed = False
        self._warm_pending = False
        self._busy_kind = None
        self._thread = threading.Thread(target=self._loop, name="voice-speaker", daemon=True)
        self._thread.start()

    # ---------------------------------------------------------------- public
    def speak(self, text, speed=None, *, kind="speech"):
        """请求朗读一段正文；立刻返回序号。只保留最新一条待合成内容。"""
        settings = ai_config.voice_settings(self.config)
        if not settings.get("enabled"):
            return None
        clean = clean_for_speech(text)
        if not clean:
            return None
        if speed is None:
            speed = settings.get("speed", 0.95)
        try:
            speed = max(0.70, min(1.30, float(speed)))
        except (TypeError, ValueError):
            speed = settings.get("speed", 0.95)
        key = cache_key(clean, speed)
        wav = self.cache_dir / (key + ".wav")
        with self._cv:
            if self._shutdown:
                return None
            if kind == "warm" and (
                    self._warmed or self._warm_pending or self._pending is not None
                    or self._busy_kind is not None):
                # 不抢占真实朗读，也不重复预热已经加载好的模型。
                return None
            self._seq += 1
            seq = self._seq
            if wav.is_file() and wav.stat().st_size > 44:
                # 命中缓存：最新一句立刻可播，先前排队/正在合成的旧句自动作废。
                self._pending = None
                cached = True
                job = None
                if kind == "warm":
                    self._warmed = True
            else:
                cached = False
                job = {"seq": seq, "id": seq, "text": clean, "speed": speed,
                       "path": str(wav), "key": key, "kind": kind}
                self._pending = job
                if kind == "warm":
                    self._warm_pending = True
                else:
                    # 真实回答挤掉了尚未开始/排队中的预热时，不能留下假的“预热中”。
                    self._warm_pending = False
                self._cv.notify_all()
        if kind == "warm":
            return None if cached else seq
        if cached:
            self._emit({"type": "audio", "seq": seq, "wav": str(wav),
                        "cached": True, "text": clean, "speed": speed})
            return seq
        # 立即告诉界面“已排队”，不必等 worker 启动/加载才第一次有反馈。
        self._emit({"type": "stage", "stage": "queued", "seq": seq})
        return seq

    def close(self):
        with self._cv:
            self._shutdown = True
            self._pending = None
            self._cv.notify_all()
            proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        try:
            self._thread.join(timeout=2.0)
        except Exception:
            pass
        self._close_proc_handles()

    def prewarm(self):
        """会话开始时预热本地声线：只加载模型并合成一句不出声的短句。"""
        try:
            if not ai_config.voice_settings(self.config).get("enabled"):
                return None
            if ai_config.language_settings(self.config).get("reply_language") != "ja":
                return None
        except Exception:
            return None
        return self.speak("おはよう。", 0.95, kind="warm")

    # --------------------------------------------------------------- internal
    def _emit(self, payload):
        try:
            self.notify(payload)
        except Exception:
            pass

    def _close_proc_handles(self):
        p = self._proc
        if p is not None:
            for stream in (p.stdin, p.stdout):
                try:
                    if stream is not None:
                        stream.close()
                except Exception:
                    pass
            self._proc = None
        fh = self._stderr_fh
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
            self._stderr_fh = None

    def _drop_proc(self):
        p = self._proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(timeout=2.0)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._close_proc_handles()

    def _ensure_proc(self):
        p = self._proc
        if p is not None and p.poll() is None:
            return p
        self._close_proc_handles()
        for label, path in (("语音运行时", self.python_exe), ("语音 worker", self.worker_script),
                            ("参考音频", self.ref_audio), ("语音模型目录", self.base_dir)):
            if not path.exists():
                raise RuntimeError("缺少%s：%s" % (label, path))
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._stderr_fh = open(self.log_path, "a", encoding="utf-8", errors="replace")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self._proc = subprocess.Popen(
            [str(self.python_exe), "-X", "utf8", str(self.worker_script),
             "--base", str(self.base_dir), "--ref", str(self.ref_audio)],
            cwd=str(self.worker_script.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self._stderr_fh, text=True, encoding="utf-8", errors="replace",
            bufsize=1, creationflags=flags)
        return self._proc

    def _send(self, job):
        p = self._proc
        line = json.dumps({"cmd": "speak", "id": job["id"], "text": job["text"],
                           "speed": job["speed"], "out": job["path"], "seed": 20261220},
                          ensure_ascii=False)
        p.stdin.write(line + "\n")
        p.stdin.flush()

    def _read_result(self, job):
        """读到本任务结果为止；中间的 ready 事件继续转发。"""
        p = self._proc
        saw_ready = False
        while True:
            line = p.stdout.readline()
            if not line:
                raise RuntimeError("语音进程提前退出（详见 runtime/voice_tts_worker.log）")
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            event = msg.get("event")
            if event == "ready":
                saw_ready = True
                self._emit({"type": "ready", "seq": job["seq"],
                            "load_s": msg.get("load_s"), "pid": p.pid})
                continue
            if msg.get("id") is None and event == "error":
                raise RuntimeError(str(msg.get("error") or "语音进程报错"))
            if msg.get("id") != job["id"]:
                continue
            if event == "error":
                raise RuntimeError(str(msg.get("error") or "语音合成失败"))
            if event == "ok":
                return msg

    def _prune_cache(self, keep_path):
        try:
            files = sorted(self.cache_dir.glob("*.wav"), key=lambda x: x.stat().st_mtime, reverse=True)
            keep = Path(keep_path)
            for f in files[40:]:
                if f != keep:
                    f.unlink(missing_ok=True)
        except Exception:
            pass

    def _loop(self):
        while True:
            with self._cv:
                while not self._shutdown and self._pending is None:
                    self._cv.wait(timeout=5.0)
                if self._shutdown:
                    return
                job = self._pending
                self._pending = None
                self._busy_kind = job.get("kind", "speech")
            try:
                fresh = self._proc is None or self._proc.poll() is not None
                if fresh:
                    self._emit({"type": "stage", "stage": "loading", "seq": job["seq"]})
                self._ensure_proc()
                self._send(job)
                if not fresh and job.get("kind", "speech") == "speech":
                    # 预热的模型已经加载好，或上一句之后进程仍在：省略“加载中”，
                    # 直接告诉用户现在真的在合成这一句。
                    self._emit({"type": "stage", "stage": "synthesizing", "seq": job["seq"]})
                result = self._read_result(job)
                self._prune_cache(job["path"])
                with self._cv:
                    self._busy_kind = None
                    self._warmed = True
                    if job.get("kind") == "warm":
                        self._warm_pending = False
                    current = (job["seq"] == self._seq and not self._shutdown)
                if job.get("kind") == "warm":
                    # 预热音频只进缓存，不触发播放事件，也不改当前朗读序号。
                    continue
                if current:
                    self._emit({"type": "audio", "seq": job["seq"], "wav": job["path"],
                                "cached": False, "text": job["text"],
                                "audio_s": result.get("audio_s"), "synth_s": result.get("synth_s"),
                                "sr": result.get("sr")})
            except Exception as exc:
                self._drop_proc()
                if self._shutdown:
                    return
                with self._cv:
                    self._busy_kind = None
                    self._warmed = False
                    if job.get("kind") == "warm":
                        self._warm_pending = False
                    current = (job["seq"] == self._seq)
                if current and job.get("kind", "speech") == "speech":
                    self._emit({"type": "error", "seq": job["seq"], "message": str(exc)})
