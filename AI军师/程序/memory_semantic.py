# -*- coding: utf-8 -*-
"""可选语义召回：本地 Ollama bge-m3 **CPU** 向量 + 便宜的余弦相似度。

设计原则：
- 只读 MemoryStore 的记忆；向量缓存写在本槽自己的目录（memory_embeddings.json）；
- 不把旧 memory 的搜索/分级/长期约定/归档逻辑推倒重来，只在原分数里加语义分；
- 嵌入服务不可用、超时、没有模型时安静退回原来的关键词 + 重要度 + 分级召回；
- 第一次调用可能较慢（模型冷加载 30s+），所以 UI 会另起后台线程 prepare_cache。
- 嵌入请求固定 options.num_gpu=0 + keep_alive=0：走 CPU，用完立即卸载，
  不和 8GB 显卡上的 qwen2.5:7b 抢显存（2026-12-20 CUDA PTX 崩溃后修正）。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import threading
import time
import urllib.request
from pathlib import Path


DEFAULT_MODEL = "bge-m3:latest"
DEFAULT_MIN_SIM = 0.46
DEFAULT_TIMEOUT = 60.0
CACHE_NAME = "memory_embeddings.json"
_CACHE_LOCK = threading.RLock()
FAIL_COOLDOWN = 120.0
_FAIL_LOCK = threading.Lock()
_FAIL_UNTIL = 0.0
_FAIL_REASON = ""


def _circuit_open():
    with _FAIL_LOCK:
        return time.time() < _FAIL_UNTIL, _FAIL_REASON


def _record_failure(e):
    global _FAIL_UNTIL, _FAIL_REASON
    with _FAIL_LOCK:
        _FAIL_UNTIL = time.time() + FAIL_COOLDOWN
        _FAIL_REASON = str(e)[:240]


def _record_success():
    global _FAIL_UNTIL, _FAIL_REASON
    with _FAIL_LOCK:
        _FAIL_UNTIL = 0.0
        _FAIL_REASON = ""


def reset_circuit():
    _record_success()


def _ollama_host():
    h = (os.environ.get("OLLAMA_HOST") or "http://127.0.0.1:11434").strip().rstrip("/")
    if not h.lower().startswith(("http://", "https://")):
        h = "http://" + h
    return h


def _memory_text(m):
    tags = m.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    return "\n".join(x for x in (
        str(m.get("title") or "").strip(),
        str(m.get("text") or "").strip(),
        "、".join(str(x) for x in tags if str(x).strip()),
    ) if x)


def _text_hash(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _cache_path(store):
    return Path(store.dir) / CACHE_NAME


def _load_cache(store, model):
    path = _cache_path(store)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if raw.get("model") == model and isinstance(raw.get("items"), dict):
            return raw["items"]
    except (OSError, ValueError, TypeError):
        pass
    return {}


def _save_cache(store, model, items):
    path = _cache_path(store)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps({"version": 1, "model": model, "items": items},
                                  ensure_ascii=False, separators=(",", ":")),
                       encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def embed_texts(texts, model=DEFAULT_MODEL, timeout=DEFAULT_TIMEOUT):
    """调用 Ollama /api/embed；返回向量列表（顺序同输入）。失败抛异常。"""
    texts = [str(t or "") for t in texts]
    if not texts:
        return []
    # 关键：不要用 GPU。8GB 显卡要留给对话模型 qwen2.5:7b；嵌入只走 CPU。
    # keep_alive=0 让本次 CPU 模型用完后立刻释放，不在后台占内存。
    payload = {"model": model or DEFAULT_MODEL, "input": texts,
               "options": {"num_gpu": 0}, "keep_alive": 0}
    req = urllib.request.Request(
        _ollama_host() + "/api/embed",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    vecs = data.get("embeddings")
    if not isinstance(vecs, list) or len(vecs) != len(texts):
        raise RuntimeError("Ollama /api/embed 返回的 embeddings 数量不对")
    out = []
    for v in vecs:
        if not isinstance(v, list) or not v:
            raise RuntimeError("Ollama /api/embed 返回了空向量")
        out.append([float(x) for x in v])
    return out


def _cosine(a, b):
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def prepare_cache(store, model=DEFAULT_MODEL, timeout=DEFAULT_TIMEOUT):
    """后台预热：为所有当前未缓存/已改写的记忆补算向量。返回数量。

    不调用 store.save()，不改 memories.json。服务不在/超时直接抛异常给调用方（后台线程会吞掉）。
    """
    with _CACHE_LOCK:
        mems = store.all_memories()
        cache = _load_cache(store, model)
        need = []
        for m in mems:
            mid = m.get("id")
            text = _memory_text(m)
            if not mid or not text:
                continue
            h = _text_hash(text)
            old = cache.get(mid)
            if not isinstance(old, dict) or old.get("hash") != h or not isinstance(old.get("vec"), list):
                need.append((mid, h, text))
        if not need:
            return 0
        vecs = embed_texts([t for _, _, t in need], model=model, timeout=timeout)
        for (mid, h, _), vec in zip(need, vecs):
            cache[mid] = {"hash": h, "vec": vec}
        # 只保留现在仍存在的记忆，清掉已删 id。
        keep = {m.get("id") for m in mems}
        cache = {k: v for k, v in cache.items() if k in keep}
        _save_cache(store, model, cache)
        return len(need)


def semantic_scores(store, query, model=DEFAULT_MODEL, timeout=DEFAULT_TIMEOUT):
    """返回 {memory_id: cosine}，包含所有有向量的记忆（阈值交由调用方/搜索决定）。"""
    q = str(query or "").strip()
    if len(q) < 2:
        return {}
    with _CACHE_LOCK:
        mems = store.all_memories()
        cache = _load_cache(store, model)
        need = []
        for m in mems:
            mid = m.get("id")
            text = _memory_text(m)
            if not mid or not text:
                continue
            h = _text_hash(text)
            old = cache.get(mid)
            if not isinstance(old, dict) or old.get("hash") != h or not isinstance(old.get("vec"), list):
                need.append((mid, h, text))
        if need:
            vecs = embed_texts([q] + [t for _, _, t in need], model=model, timeout=timeout)
            qvec = vecs[0]
            for (mid, h, _), vec in zip(need, vecs[1:]):
                cache[mid] = {"hash": h, "vec": vec}
            keep = {m.get("id") for m in mems}
            cache = {k: v for k, v in cache.items() if k in keep}
            _save_cache(store, model, cache)
        else:
            qvec = embed_texts([q], model=model, timeout=timeout)[0]
        scores = {}
        for m in mems:
            mid = m.get("id")
            ent = cache.get(mid)
            if isinstance(ent, dict) and isinstance(ent.get("vec"), list):
                scores[mid] = round(_cosine(qvec, ent["vec"]), 4)
        return scores


def recall(store, query, state=None, limit=5, max_chars=1000,
           update_hits=True, mention_ok=True, persist=True, enabled=True,
           embed_model=DEFAULT_MODEL, min_sim=DEFAULT_MIN_SIM,
           timeout=DEFAULT_TIMEOUT):
    """搜索前加一层语义分；异常时静默回退到 MemoryStore.search 原逻辑。

    返回 (selected, info)。info 说明语义是否真生效，方便日志/验证/排查。
    """
    info = {"ok": False, "error": None, "candidates": 0, "top": [],
            "enabled": bool(enabled)}
    scores = {}
    open_now, reason = _circuit_open()
    if enabled and open_now:
        info["error"] = "semantic circuit open: " + reason
    elif enabled and query and len(str(query).strip()) >= 2:
        try:
            scores = semantic_scores(store, query, model=embed_model, timeout=timeout)
            _record_success()
            info["ok"] = True
            info["candidates"] = sum(1 for s in scores.values() if s >= float(min_sim))
            top = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:8]
            info["top"] = top
        except Exception as e:  # 离线/超时/模型没拉下来：不能影响原有召回
            info["error"] = str(e)[:240]
            _record_failure(e)
            scores = {}
    selected = store.search(query, state, limit=limit, max_chars=max_chars,
                            update_hits=update_hits, mention_ok=mention_ok, persist=persist,
                            semantic_scores=scores, semantic_min_sim=float(min_sim))
    info["selected"] = [{"id": m.get("id"), "title": m.get("title"),
                         "score": m.get("_score"), "semantic": scores.get(m.get("id"))}
                        for m in selected]
    return selected, info
