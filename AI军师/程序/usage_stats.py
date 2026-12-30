# -*- coding: utf-8 -*-
"""艾琳的 token 用量簿。

记录每一次成功调用的 prompt / completion / total token，按「总计」「按天」「按服务」三个维度
落在 AI军师/runtime/usage_stats.json。只做统计，不参与对话逻辑；写失败不影响聊天。
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = ROOT / "runtime"
FILE = RUNTIME / "usage_stats.json"
_lock = threading.Lock()


def _blank_bucket():
    return {"calls": 0, "prompt": 0, "completion": 0, "total": 0}


def _load():
    try:
        with open(FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("version") == 1:
            data.setdefault("total", _blank_bucket())
            data.setdefault("days", {})
            data.setdefault("providers", {})
            return data
    except Exception:
        pass
    return {"version": 1, "total": _blank_bucket(), "days": {}, "providers": {}}


def _add(bucket, prompt, completion, total):
    bucket["calls"] += 1
    bucket["prompt"] += prompt
    bucket["completion"] += completion
    bucket["total"] += total


def record(res, label=""):
    """res 是 ai_backend.ask 的返回值；缺失字段按 0 计。"""
    try:
        prompt = int(res.get("prompt_tokens") or 0)
        completion = int(res.get("tokens") or 0)
        total = int(res.get("total_tokens") or 0) or (prompt + completion)
    except (TypeError, ValueError):
        prompt = completion = total = 0
    if total <= 0 and prompt <= 0 and completion <= 0:
        return
    pid = str(res.get("provider_id") or res.get("provider") or "unknown")
    name = str(label or res.get("provider") or pid)
    model = str(res.get("model") or "")
    day = time.strftime("%Y-%m-%d")
    with _lock:
        data = _load()
        _add(data["total"], prompt, completion, total)
        _add(data.setdefault("days", {}).setdefault(day, _blank_bucket()),
             prompt, completion, total)
        prov = data["providers"].setdefault(pid, _blank_bucket())
        _add(prov, prompt, completion, total)
        prov["name"] = name
        prov["model"] = model
        prov["last_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            RUNTIME.mkdir(parents=True, exist_ok=True)
            tmp = str(FILE) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, FILE)
        except OSError:
            pass


def snapshot():
    """给界面用：总计、今天、最近 7 天（补零）、按服务。"""
    data = _load()
    days_map = data.get("days", {})
    today = days_map.get(time.strftime("%Y-%m-%d"), _blank_bucket())
    days = sorted(days_map.items())[-7:]
    # 连续 7 天（含今天，缺的天补 0），给柱状图用
    days7 = []
    for back in range(6, -1, -1):
        key = time.strftime("%Y-%m-%d", time.localtime(time.time() - back * 86400))
        days7.append((key, dict(days_map.get(key, _blank_bucket()))))
    providers = sorted(data.get("providers", {}).items(),
                       key=lambda kv: -int(kv[1].get("total") or 0))
    return {
        "total": dict(data.get("total", _blank_bucket())),
        "today": dict(today),
        "days": [(k, dict(v)) for k, v in days],
        "days7": days7,
        "providers": [(k, dict(v)) for k, v in providers],
        "file": str(FILE),
    }


def reset():
    """清空统计（只删统计文件，不动配置和记忆）。"""
    with _lock:
        try:
            if FILE.exists():
                FILE.unlink()
        except OSError:
            pass
