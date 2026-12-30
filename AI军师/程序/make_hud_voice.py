# -*- coding: utf-8 -*-
"""用现有 DeepFish 日语声线预录旅途 HUD 的四类短提示。

特点：
- 完全复用主军师现有的 GPT-SoVITS v5turbo worker 和同一段参考音；
- 生成结果放在独立目录 AI军师\\语音预录\\，不经过 runtime\\voice_cache，
  所以不会被主程序的最近 40 条缓存清理删掉；
- 重新运行本脚本可以重录；以后加新提示，只需在 CUES 里加一项再运行。

示例：
    python make_hud_voice.py                 # 重录全部四类
    python make_hud_voice.py --only danger   # 只重录危险提示
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ai_config
import voice_tts


OUT_DIR = ROOT / "语音预录"
MANIFEST_PATH = OUT_DIR / "manifest.json"
LOG_PATH = ROOT / "runtime" / "hud_prerecord.log"
SEED = 20261220

# cue 名称与 hud_state.HudTracker 事件里的 cue 一一对应。
CUES = {
    "area": {
        "file": "cue_area.wav",
        "text_ja": "あっ、新しい場所に着いたみたい。まずは周りをよく見て、無理はしないでね。",
        "text_zh": "好像到新地方了。先好好看看周围，别勉强。",
    },
    "rare": {
        "file": "cue_rare.wav",
        "text_ja": "お宝みたい！何に使えるか、しっかり確認してから決めようね。",
        "text_zh": "好像是好东西！先确认用途再决定怎么用。",
    },
    "loot": {
        "file": "cue_loot.wav",
        "text_ja": "新しい物を手に入れたね。ちゃんとしまっておこう。",
        "text_zh": "得到新东西了呢。好好收起来吧。",
    },
    "danger": {
        "file": "cue_danger.wav",
        "text_ja": "危ない！体力が残りわずかだよ。すぐに下がって、回復して！",
        "text_zh": "危险！体力只剩一点了。快退下恢复！",
    },
}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def wav_info(path):
    with wave.open(str(path), "rb") as w:
        channels = w.getnchannels()
        width = w.getsampwidth()
        rate = w.getframerate()
        frames = w.getnframes()
    if channels != 1 or width != 2 or frames <= 0:
        raise ValueError(f"不是预期的单声道 16-bit WAV：{path}")
    return {"sr": rate, "frames": frames, "duration_s": round(frames / float(rate), 3)}


def load_existing_manifest():
    try:
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            old = json.load(f)
        return old if isinstance(old, dict) else {}
    except (OSError, ValueError):
        return {}


def main():
    parser = argparse.ArgumentParser(description="预录艾琳 HUD 的 DeepFish 日语提示音")
    parser.add_argument("--only", default="", help="逗号分隔的 cue：area,rare,loot,danger；留空为全部")
    parser.add_argument("--speed", type=float, default=None, help="语速倍率，默认读取军师当前语音设置")
    args = parser.parse_args()

    cfg = ai_config.load_config()
    current_speed = ai_config.voice_settings(cfg).get("speed", 0.95)
    speed = float(current_speed if args.speed is None else args.speed)
    speed = max(0.70, min(1.30, speed))
    selected = [x.strip() for x in args.only.split(",") if x.strip()] or list(CUES)
    bad = [x for x in selected if x not in CUES]
    if bad:
        parser.error("未知的 cue：%s（可选：%s）" % (", ".join(bad), ", ".join(CUES)))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log_fh = open(LOG_PATH, "a", encoding="utf-8", errors="replace")
    log_fh.write("\n===== %s prerecord %s =====\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), ",".join(selected)))
    log_fh.flush()
    env = dict(os.environ)
    env.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    cmd = [str(voice_tts.DEFAULT_RUNTIME_PYTHON), "-X", "utf8", str(voice_tts.WORKER_SCRIPT),
           "--base", str(voice_tts.DEFAULT_BASE), "--ref", str(voice_tts.DEFAULT_REF)]
    print("启动现有 DeepFish 语音 worker，首次加载模型需要等候…", flush=True)
    proc = subprocess.Popen(
        cmd, cwd=str(HERE), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log_fh,
        text=True, encoding="utf-8", errors="replace", bufsize=1, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    manifest = load_existing_manifest()
    manifest.update({
        "version": 1,
        "voice_name": "DeepFish",
        "voice_tag": voice_tts.VOICE_TAG,
        "engine": "GPT-SoVITS v5turbo",
        "language": "ja",
        "speed": speed,
        "seed": SEED,
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": "按事件类别预录的通用短句，不是动态文本朗读；DeepFish 日语声线。",
    })
    cues = manifest.get("cues") if isinstance(manifest.get("cues"), dict) else {}
    failed = False
    try:
        for idx, cue in enumerate(selected, 1):
            item = CUES[cue]
            out = OUT_DIR / item["file"]
            req = {"cmd": "speak", "id": idx, "text": item["text_ja"], "speed": speed,
                   "out": str(out), "seed": SEED}
            print(f"[{idx}/{len(selected)}] 合成 {cue}: {item['text_ja']}", flush=True)
            proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            while True:
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"语音 worker 提前退出（详情见 {LOG_PATH}）")
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                event = msg.get("event")
                if event == "ready":
                    print(f"  声线已加载，用时 {msg.get('load_s')} 秒", flush=True)
                    continue
                if msg.get("id") != idx:
                    continue
                if event == "error":
                    raise RuntimeError(str(msg.get("error") or "语音合成失败"))
                if event == "ok":
                    break
            info = wav_info(out)
            entry = {
                "file": item["file"],
                "text_ja": item["text_ja"],
                "text_zh": item["text_zh"],
                "cue": cue,
                "duration_s": info["duration_s"],
                "sr": info["sr"],
                "channels": 1,
                "speed": speed,
                "seed": SEED,
                "voice": "DeepFish",
                "engine": "GPT-SoVITS v5turbo",
                "sha256": sha256_file(out),
            }
            cues[cue] = entry
            manifest["cues"] = cues
            # 每合成一条就写一次，避免中途失败连已成功的记录都丢掉。
            tmp = MANIFEST_PATH.with_suffix(".json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
            os.replace(tmp, MANIFEST_PATH)
            print(f"  -> {out}  {info['duration_s']:.2f} 秒，{info['sr']} Hz", flush=True)
        print("完成。清单：" + str(MANIFEST_PATH), flush=True)
    except Exception as exc:
        failed = True
        print("失败：" + str(exc), file=sys.stderr, flush=True)
        return_code = 1
    else:
        return_code = 0
    finally:
        try:
            if proc.poll() is None:
                proc.stdin.write(json.dumps({"cmd": "shutdown"}) + "\n")
                proc.stdin.flush()
                proc.stdin.close()
                proc.wait(timeout=6)
        except Exception:
            try:
                proc.terminate()
            except Exception:
                pass
        log_fh.close()
    return return_code


if __name__ == "__main__":
    raise SystemExit(main())
