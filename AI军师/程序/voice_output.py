# -*- coding: utf-8 -*-
"""艾琳语音的本地输出路由器（电脑音响 / 蓝牙耳机）。

不依赖 Windows 当前默认输出：用 PortAudio(sounddevice) 指定设备播放 TTS 的 WAV。
- 默认 ``speakers``：优先电脑内置扬声器；
- ``bluetooth``：优先蓝牙 A2DP 输出；未连接/打不开/播放失败时回退电脑音响并带出原因。
- 只负责本地播放；桌宠自己的朗读通道不在此模块内。
"""
from __future__ import annotations

import threading
import time
import wave
from pathlib import Path

import numpy as np

try:
    import sounddevice as sd
except Exception:  # 允许没有声卡的测试/无头环境导入本模块，只在播放时报错
    sd = None

VALID_OUTPUTS = ("speakers", "bluetooth")
OUTPUT_LABELS = {"speakers": "电脑音响", "bluetooth": "蓝牙耳机"}
DEFAULT_OUTPUT = "speakers"


def normalize_output(value):
    value = str(value or "").strip().lower()
    return value if value in VALID_OUTPUTS else DEFAULT_OUTPUT


def _flat(text):
    return " ".join(str(text or "").split())


def _is_bluetooth(name):
    s = _flat(name).lower()
    return any(k in s for k in (
        "蓝牙", "bluetooth", "wireless", "airpods", "耳机", "headphones",
        "headset", "freebuds", "buds", "wf-", "wh-", "lp40", "handsfree", "hands-free"))


def _bt_rank(name):
    """蓝牙里优先立体声 A2DP，避开 8k/16k 的免提电话端点。"""
    s = _flat(name).lower()
    score = 0
    if any(k in s for k in ("stereo", "立体声", "a2dp", "high fidelity", "高质量")):
        score -= 4
    if any(k in s for k in ("handsfree", "hands-free", "hands free", "hf audio", "ag audio", "免提")):
        score += 8
    return score


def _api_rank(api):
    a = str(api or "").lower()
    # MME/WASAPI 的常规输出只列当前启用的设备，且 MME 能直接播放 32k TTS；
    # WDM-KS 会残留已断开的蓝牙“幽灵端口”，因此最后才考虑。
    if "mme" in a:
        return 0
    if "directsound" in a:
        return 1
    if "wasapi" in a:
        return 2
    if "wdm-ks" in a:
        return 9
    return 5


def _collect(devices, host_names):
    out = []
    for i, d in enumerate(devices or []):
        try:
            if int(d.get("max_output_channels", 0)) <= 0:
                continue
            h = int(d.get("hostapi", 0))
            api = host_names[h] if 0 <= h < len(host_names) else ""
            out.append({"index": i, "name": _flat(d.get("name", "")), "api": str(api or ""),
                        "max_output_channels": int(d.get("max_output_channels", 0))})
        except Exception:
            continue
    return out


def resolve_output_target(mode, devices=None, host_names=None, sd_module=None):
    """选择实际输出端点。

    返回 dict：ok/requested/actual/device/name/api/fallback/note。
    ``actual`` 为最终理想目标（未真正播放）；蓝牙不可用时会直接返回回退电脑音响的方案。
    """
    requested = normalize_output(mode)
    mod = sd_module if sd_module is not None else sd
    if mod is None:
        return {"ok": False, "requested": requested, "actual": requested, "device": None,
                "name": "", "api": "", "fallback": False, "note": "本机没有可用的音频播放库 sounddevice"}
    try:
        if devices is None:
            devices = mod.query_devices()
        if host_names is None:
            host_names = [h.get("name", "") for h in mod.query_hostapis()]
        rows = _collect(devices, host_names)
    except Exception as exc:
        return {"ok": False, "requested": requested, "actual": requested, "device": None,
                "name": "", "api": "", "fallback": False, "note": "读取播放设备失败：" + str(exc)[:120]}

    classic = [r for r in rows if _api_rank(r["api"]) < 9]
    # 支持 WDM-KS 作为最后备选，但只在没有常规端点时。
    search = classic or rows

    if requested == "bluetooth":
        matches = [r for r in search if _is_bluetooth(r["name"])]
        if matches:
            best = min(matches, key=lambda r: (_api_rank(r["api"]) + _bt_rank(r["name"]), r["index"]))
            return {"ok": True, "requested": requested, "actual": "bluetooth",
                    "device": best["index"], "name": best["name"], "api": best["api"],
                    "fallback": False, "note": ""}
        # 蓝牙不可用：立即改用电脑音响并保留用户的选择，下次播放会重新找耳机。
        fallback = _resolve_speakers(search)
        if fallback.get("ok"):
            fallback["requested"] = requested
            fallback["fallback"] = True
            fallback["note"] = "蓝牙耳机未连接或不可用，已自动改用电脑音响"
            return fallback
        return {"ok": False, "requested": requested, "actual": "bluetooth", "device": None,
                "name": "", "api": "", "fallback": False, "note": "蓝牙耳机和备用的电脑音响都不可用"}

    return _resolve_speakers(search)


def _resolve_speakers(rows):
    non_bt = [r for r in rows if not _is_bluetooth(r["name"])]
    named = [r for r in non_bt if any(k in r["name"].lower() for k in (
        "扬声器", "speakers", "speaker", "realtek", "立体声", "stereo", "内置输出", "audio output"))]
    pool = named or non_bt or rows
    if not pool:
        return {"ok": False, "requested": "speakers", "actual": "speakers", "device": None,
                "name": "", "api": "", "fallback": False, "note": "没有找到可用的电脑音响输出设备"}
    best = min(pool, key=lambda r: (_api_rank(r["api"]), r["index"]))
    return {"ok": True, "requested": "speakers", "actual": "speakers",
            "device": best["index"], "name": best["name"], "api": best["api"],
            "fallback": False, "note": ""}


def read_wave(path):
    """读 16-bit PCM WAV，返回 (float32 numpy [n] 或 [n,ch], samplerate)。"""
    with wave.open(str(path), "rb") as w:
        ch = int(w.getnchannels())
        sw = int(w.getsampwidth())
        sr = int(w.getframerate())
        frames = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError("只支持 16-bit PCM WAV（语音合成当前输出格式）")
    arr = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        arr = arr.reshape(-1, ch)
    return arr, sr


def _resample_linear(arr, sr, new_sr):
    if int(sr) == int(new_sr) or len(arr) == 0:
        return arr
    n = int(round(len(arr) * float(new_sr) / float(sr)))
    old_t = np.arange(len(arr), dtype=np.float64)
    new_t = np.linspace(0, len(arr) - 1, max(1, n), dtype=np.float64)
    if arr.ndim == 1:
        return np.interp(new_t, old_t, arr).astype(np.float32)
    return np.column_stack([np.interp(new_t, old_t, arr[:, c]).astype(np.float32)
                            for c in range(arr.shape[1])])


class VoiceOutputPlayer:
    """后台播放器：一次只保留最新一句，可被 stop 立即打断，结果经 notify 回主线程。"""

    def __init__(self, notify=None, log=None, sd_module=None):
        self._notify = notify or (lambda _ev: None)
        self._log = log or (lambda _m: None)
        self._sd = sd_module if sd_module is not None else sd
        self._lock = threading.Lock()
        self._generation = 0
        self._thread = None
        self._last_target = None

    def _query_devices(self):
        if self._sd is None:
            raise RuntimeError("本机没有可用的音频播放库 sounddevice")
        return self._sd.query_devices(), [h.get("name", "") for h in self._sd.query_hostapis()]

    def resolve(self, mode):
        try:
            devs, hosts = self._query_devices()
            return resolve_output_target(mode, devs, hosts, sd_module=self._sd)
        except Exception as exc:
            return {"ok": False, "requested": normalize_output(mode), "actual": normalize_output(mode),
                    "device": None, "name": "", "api": "", "fallback": False,
                    "note": "读取播放设备失败：" + str(exc)[:120]}

    def play(self, wav, mode="speakers", meta=None):
        """后台开始播放；返回同步的选路结果（可能已回退为电脑音响）。"""
        meta = dict(meta or {})
        target = self.resolve(mode)
        if not target.get("ok"):
            self._emit({"type": "failed", **meta, "message": target.get("note") or "找不到播放设备"})
            return target
        with self._lock:
            self._generation += 1
            gen = self._generation
            self._last_target = dict(target)
        try:
            if self._sd is not None:
                self._sd.stop()
        except Exception:
            pass
        th = threading.Thread(target=self._run, name="voice-output", daemon=True,
                              args=(gen, str(wav), target, meta))
        with self._lock:
            self._thread = th
        th.start()
        return target

    def stop(self):
        with self._lock:
            self._generation += 1
        try:
            if self._sd is not None:
                self._sd.stop()
        except Exception:
            pass

    def _emit(self, payload):
        try:
            self._notify(payload)
        except Exception:
            self._log("voice_output notify error")

    def _run(self, gen, wav, target, meta):
        try:
            data, sr = read_wave(wav)
            if data.size == 0:
                raise ValueError("WAV 是空的")
            used = target
            try:
                self._play_on(used["device"], data, sr)
            except Exception as exc:
                if used.get("actual") != "bluetooth":
                    raise
                # 端点刚才还在、播放时却掉线：再找电脑音响补播，不让用户漏听。
                self._log("bluetooth play failed, fallback to speakers: " + repr(exc)[:200])
                devs, hosts = self._query_devices()
                fb = resolve_output_target("speakers", devs, hosts, sd_module=self._sd)
                if not fb.get("ok"):
                    raise
                fb["requested"] = "bluetooth"
                fb["fallback"] = True
                fb["note"] = "蓝牙耳机播放失败，已改用电脑音响"
                used = fb
                self._play_on(used["device"], data, sr)
            with self._lock:
                current = (gen == self._generation)
            if current:
                self._emit({"type": "played", "ok": True, **meta,
                            "used": used.get("actual"), "device": used.get("device"),
                            "device_name": used.get("name"), "fallback": bool(used.get("fallback")),
                            "note": used.get("note") or ""})
        except Exception as exc:
            with self._lock:
                current = (gen == self._generation)
            if current:
                self._emit({"type": "failed", "ok": False, **meta,
                            "message": "语音没法送到播放设备：" + str(exc)[:160]})

    def _play_on(self, index, data, sr):
        use_sr = int(sr)
        try:
            self._sd.check_output_settings(device=index, samplerate=use_sr,
                                           channels=1 if data.ndim == 1 else data.shape[1],
                                           dtype="float32")
        except Exception:
            try:
                default_rate = int(round(float(self._sd.query_devices(index).get("default_samplerate") or sr)))
                if default_rate > 0 and default_rate != use_sr:
                    data = _resample_linear(data, use_sr, default_rate)
                    use_sr = default_rate
            except Exception:
                pass
        self._sd.play(data, use_sr, device=index, blocking=True)
