# -*- coding: utf-8 -*-
"""把军师已经生成的日语语音异步送给 Live2D 桌宠。

AI 军师仍然是唯一的声音来源：这里不合成、不读取音频内容，只把
「中文气泡正文 + 已有 WAV 的绝对路径」交给桌宠新的 /v1/speech。
网络请求在后台线程完成，结果通过 notify({"type": "result", ...}) 回主线程；
调用方可在失败或超时时回退到本机 winsound。
"""
from __future__ import annotations

import threading
import traceback
from pathlib import Path

import live2d_link


# 桌宠最多等 15 秒才开始朗读；超时会明确取消渲染器。客户端必须比它再长，
# 免得本机先回退开声，而桌宠还把这句当作“仍可开始”的任务。
PET_SPEECH_REQUEST_TIMEOUT = 20.0


class PetSpeechBridge:
    """一次只认可最新一条请求；旧线程晚到的结果会被丢弃。"""

    def __init__(self, config_supplier, notify=None, log=None,
                 request_timeout=PET_SPEECH_REQUEST_TIMEOUT,
                 link_factory=None):
        self._config_supplier = config_supplier
        self._notify = notify or (lambda _event: None)
        self._log = log or (lambda _message: None)
        self.request_timeout = float(request_timeout)
        self._link_factory = link_factory or live2d_link.Live2DLink
        self._lock = threading.Lock()
        self._generation = 0

    def _config(self):
        try:
            cfg = self._config_supplier()
        except Exception:
            return {}
        return dict(cfg) if isinstance(cfg, dict) else {}

    def available(self):
        """是否配置了可以尝试的桌宠链路；真正连通性由后台请求判断。"""
        cfg = self._config()
        return bool(cfg.get("enabled")) and bool(str(cfg.get("token") or "").strip())

    def speak(self, seq, text, wav, show_bubble=True):
        """异步请求桌宠朗读。已提交请求返回 True，否则 False（应直接走本地播放）。

        seq 是军师语音事件的序号，只用于结果配对；不进入 HTTP 请求体。
        show_bubble=False 时只播放声音，不显示桌宠气泡。
        """
        if seq is None or not isinstance(text, str) or not text.strip():
            return False
        try:
            wav_path = str(Path(wav).resolve())
        except Exception:
            return False
        cfg = self._config()
        if not cfg.get("enabled") or not str(cfg.get("token") or "").strip():
            return False
        with self._lock:
            self._generation += 1
            generation = self._generation
        thread = threading.Thread(
            target=self._deliver, name="pet-speech",
            args=(generation, seq, cfg, text.strip(), wav_path, bool(show_bubble)), daemon=True)
        thread.start()
        return True

    def bubble(self, seq, text):
        """异步请求桌宠只显示气泡，不合成也不播放声音。"""
        if seq is None or not isinstance(text, str) or not text.strip():
            return False
        cfg = self._config()
        if not cfg.get("enabled") or not str(cfg.get("token") or "").strip():
            return False
        with self._lock:
            self._generation += 1
            generation = self._generation
        thread = threading.Thread(
            target=self._deliver_bubble, name="pet-bubble",
            args=(generation, seq, cfg, text.strip()), daemon=True)
        thread.start()
        return True

    def _deliver(self, generation, seq, cfg, text, wav_path, show_bubble=True):
        try:
            link = self._link_factory(cfg, request_timeout=self.request_timeout)
            if show_bubble:
                result = link.speak(text, wav_path)
            else:
                result = link.speak(text, wav_path, show_bubble=False)
        except Exception:
            self._log("pet_speech worker error: " + traceback.format_exc())
            result = {"ok": False, "error": {"code": "speech_bridge_error",
                                              "message": "语音转发线程出错"}}
        if not isinstance(result, dict):
            result = {"ok": False, "error": {"code": "bad_response",
                                              "message": "语音转发结果格式不正确"}}
        with self._lock:
            if generation != self._generation:
                return
        if result.get("ok"):
            event = {"type": "result", "seq": seq, "ok": True,
                     "duration_s": result.get("duration_s"),
                     "speech_id": result.get("speech_id")}
        else:
            err = result.get("error")
            event = {"type": "result", "seq": seq, "ok": False,
                     "error": err if isinstance(err, dict) else
                     {"code": "speech_failed", "message": "暂时无法交给桌宠朗读"}}
        try:
            self._notify(event)
        except Exception:
            self._log("pet_speech notify error: " + traceback.format_exc())

    def _deliver_bubble(self, generation, seq, cfg, text):
        try:
            link = self._link_factory(cfg, request_timeout=self.request_timeout)
            result = link.bubble(text)
        except Exception:
            self._log("pet bubble worker error: " + traceback.format_exc())
            result = {"ok": False, "error": {"code": "speech_bridge_error",
                                              "message": "气泡转发线程出错"}}
        if not isinstance(result, dict):
            result = {"ok": False, "error": {"code": "bad_response",
                                              "message": "气泡转发结果格式不正确"}}
        with self._lock:
            if generation != self._generation:
                return
        if result.get("ok"):
            event = {"type": "result", "seq": seq, "ok": True, "bubble": True,
                     "duration_s": result.get("duration_s"),
                     "speech_id": result.get("speech_id")}
        else:
            err = result.get("error")
            event = {"type": "result", "seq": seq, "ok": False, "bubble": True,
                     "error": err if isinstance(err, dict) else
                     {"code": "speech_failed", "message": "暂时无法显示桌宠气泡"}}
        try:
            self._notify(event)
        except Exception:
            self._log("pet bubble notify error: " + traceback.format_exc())

    def _stop_worker(self, cfg):
        try:
            link = self._link_factory(cfg, request_timeout=1.5)
            result = link.stop_speech()
            if not result.get("ok"):
                self._log("pet speech stop: " + live2d_link.describe_error(result))
        except Exception:
            self._log("pet_speech stop error: " + traceback.format_exc())

    def stop(self):
        """作废尚未回来的结果，并请桌宠停下正在念的那条（不阻塞主线程）。"""
        with self._lock:
            self._generation += 1
        cfg = self._config()
        if not cfg.get("enabled") or not str(cfg.get("token") or "").strip():
            return
        threading.Thread(target=self._stop_worker, name="pet-speech-stop",
                         args=(cfg,), daemon=True).start()
