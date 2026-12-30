# -*- coding: utf-8 -*-
"""艾琳本地日语语音 worker（被 voice_tts.VoiceSpeaker 以子进程常驻）。

协议：stdin/stdout 每行一个 JSON；stdout 只留给协议，TTS 库自己的 print 都走 stderr。
模型：GPT-SoVITS v5turbo + 已选定的 DeepFish 标准声线（离线、本机 GPU）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
import wave
from pathlib import Path

import numpy as np


PROMPT = "わたくしへのご意見、ご要望などはこちらの意見欄にご記入ください。"
# 8GB 显卡还要和游戏/桌宠共用；减少 PyTorch 分配器碎片。必须在首次 import torch 前设置。
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")


def emit(out, payload):
    out.write(json.dumps(payload, ensure_ascii=False) + "\n")
    out.flush()


def write_wav(path, audio, sr):
    arr = np.asarray(audio)
    if arr.ndim > 1:
        arr = arr.reshape(-1)
    if arr.dtype != np.int16:
        arr = (np.clip(arr, -1.0, 1.0) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(sr))
        w.writeframes(arr.tobytes())
    return len(arr) / float(sr)


def load_tts(base: Path):
    os.chdir(base)
    for p in (str(base / "GPT_SoVITS"), str(base)):
        if p not in sys.path:
            sys.path.insert(0, p)
    from GPT_SoVITS.TTS_infer_pack.TTS import TTS, TTS_Config  # noqa: E402

    configs = {
        "device": "cuda",
        "is_half": True,
        "version": "v5turbo",
        "t2s_weights_path": "GPT_SoVITS/pretrained_models/s1v3.ckpt",
        "vits_weights_path": "GPT_SoVITS/pretrained_models/gsv-v5-pretrained/s2Gv5turbo.pth",
        "cnhuhbert_base_path": "GPT_SoVITS/pretrained_models/chinese-hubert-base",
        "bert_base_path": "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
    }
    return TTS(TTS_Config({"custom": configs}))


def synthesize(tts, text, speed, ref, out_path, seed=20261220):
    req = {
        "text": text,
        "text_lang": "ja",
        "ref_audio_path": str(ref),
        "prompt_text": PROMPT,
        "prompt_lang": "ja",
        "top_k": 10,
        "top_p": 1.0,
        "temperature": 0.7,
        "text_split_method": "cut5",
        "batch_size": 1,
        "speed_factor": float(speed),
        "seed": int(seed),
        "parallel_infer": True,
        "repetition_penalty": 1.35,
        "streaming_mode": False,
    }
    t0 = time.perf_counter()
    pieces = []
    sr = 32000
    for chunk_sr, audio in tts.run(req):
        sr = int(chunk_sr)
        arr = np.asarray(audio)
        if arr.dtype != np.int16:
            arr = (np.clip(arr, -1.0, 1.0) * 32767).astype(np.int16)
        pieces.append(arr.reshape(-1))
    if not pieces:
        raise RuntimeError("语音模型没有返回音频")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    audio_s = write_wav(tmp, np.concatenate(pieces), sr)
    os.replace(tmp, out_path)
    return audio_s, time.perf_counter() - t0, sr


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=r"D:\ai\tts\GPT-SoVITS")
    parser.add_argument("--ref", default=str(Path(__file__).resolve().parent / "voice_assets" / "deepfish_ja_ref.wav"))
    args = parser.parse_args()

    proto = sys.stdout
    try:
        proto.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    except Exception:
        pass
    try:
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    sys.stdout = sys.stderr  # TTS 库自己的 print 不能污染 JSON 行协议

    tts = None
    load_s = None
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except Exception as exc:
            emit(proto, {"event": "error", "id": None, "error": "无效请求: %s" % exc})
            continue
        cmd = msg.get("cmd")
        if cmd == "shutdown":
            break
        if cmd != "speak":
            emit(proto, {"event": "error", "id": msg.get("id"), "error": "未知指令"})
            continue
        jid = msg.get("id")
        try:
            if tts is None:
                t_load = time.perf_counter()
                # 如果另一段语音刚退出、显存还没完全回收，先等它释放再重试；
                # 只有明确的 CUDA OOM 才重试，缺文件/配置错误马上抛出。
                for attempt in range(3):
                    try:
                        tts = load_tts(Path(args.base))
                        break
                    except Exception as exc:
                        msg = str(exc).lower()
                        if attempt >= 2 or "out of memory" not in msg:
                            raise
                        try:
                            import gc
                            gc.collect()
                            import torch
                            if torch.cuda.is_available():
                                torch.cuda.empty_cache()
                                torch.cuda.ipc_collect()
                        except Exception:
                            pass
                        time.sleep(2.0 * (attempt + 1))
                load_s = round(time.perf_counter() - t_load, 3)
                emit(proto, {"event": "ready", "id": jid, "load_s": load_s})
            text = str(msg.get("text") or "").strip()
            if not text:
                raise ValueError("空白播报文本")
            audio_s, synth_s, sr = synthesize(
                tts, text, float(msg.get("speed", 0.95)), args.ref, msg.get("out"),
                seed=int(msg.get("seed", 20261220)))
            emit(proto, {
                "event": "ok", "id": jid, "wav": str(msg.get("out")),
                "audio_s": round(audio_s, 3), "synth_s": round(synth_s, 3),
                "sr": sr, "load_s": load_s, "speed": float(msg.get("speed", 0.95)),
            })
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
            emit(proto, {"event": "error", "id": jid, "error": str(exc)[:300]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
