# -*- coding: utf-8 -*-
"""模型接入层：本地 Ollama 与 OpenAI 兼容的云端/本地服务。

对外入口：
    probe(provider)              轻量检查单个配置的地址/Key/模型是否可用
    config_problem(provider)     返回未填写完整的提示；空字符串表示配置完整
    ask(messages, cfg, ...)      发一轮对话；按 providers 数组从上到下依次尝试

providers 数组的顺序就是“API 队列”。任何一条失败（余额/额度不足、限流、
Key 被拒、网络超时、服务错误、空回答等）会自动换下一条，直到有人回答。
凭据只在请求头的 Authorization 里发送；不写进返回值或日志。
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import ai_config

HERE = Path(__file__).resolve().parent

# 本机 8GB 显存放不下两个 7B。所有本地 Ollama 调用（聊天、记忆整理、复核、
# 按需日记）都在这把锁前排队；换模型时先让上一个立刻卸载（keep_alive=0）。
_LOCAL_LOCK = threading.RLock()
_LOCAL_LOADED = {"base": "", "model": ""}


ERROR_KIND_LABELS = {
    "config": "配置不完整",
    "quota": "额度/余额不足",
    "rate_limit": "限流",
    "auth": "API Key 被拒",
    "model_or_url": "地址或模型名不对",
    "request": "请求被拒",
    "timeout": "超时",
    "network": "连接失败",
    "server": "服务端错误",
    "http": "HTTP 错误",
    "vision_unsupported": "模型不支持看图",
    "empty_response": "返回空回答",
    "format": "返回格式异常",
    "unknown": "失败",
    "all_failed": "队列全部失败",
}


class ProviderError(RuntimeError):
    """带分类的模型错误；error_kind 用于说明怎么失败的，消息永不包含 Key。"""

    def __init__(self, message, *, error_kind="unknown", http_status=None, error_code=None):
        super().__init__(message)
        self.error_kind = error_kind
        self.http_status = http_status
        self.error_code = error_code


def error_kind_label(kind):
    return ERROR_KIND_LABELS.get(str(kind or "unknown"), "失败")


def is_local(provider):
    try:
        host = (urllib.parse.urlparse(provider.get("base_url", "")).hostname or "").lower()
    except Exception:
        return False
    return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def provider_label(provider):
    return "本地" if is_local(provider) else "云端"


def config_problem(provider):
    """不联网的配置检查。返回空字符串表示可以按这一条发起请求。"""
    if not isinstance(provider, dict):
        return "配置格式不对"
    if not _base(provider):
        return "还没有填写 API 地址（Base URL）"
    if not str(provider.get("model") or "").strip():
        return "还没有填写模型名"
    if provider.get("kind") != "ollama" and not str(provider.get("api_key") or "").strip() and not is_local(provider):
        return "还没有填写 API Key"
    return ""


def _num(value, default, cast=float):
    try:
        return cast(value)
    except (TypeError, ValueError):
        return default


def _base(provider):
    return str(provider.get("base_url") or "").strip().rstrip("/")


def _headers(provider):
    h = {"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"}
    key = str(provider.get("api_key") or "").strip()
    if key:
        h["Authorization"] = "Bearer " + key
    return h


def _http_error(e):
    """把 HTTP 错误变成友好且不泄密的说明，并分类。返回 (message, kind)。"""
    code = getattr(e, "code", 0) or 0
    try:
        detail = e.read().decode("utf-8", errors="replace")[:700]
    except Exception:
        detail = ""
    low = detail.lower()
    error_code = ""
    try:
        obj = json.loads(detail)
        err = obj.get("error", obj) if isinstance(obj, dict) else {}
        if isinstance(err, dict):
            error_code = str(err.get("code") or err.get("type") or "")
            low += " " + error_code.lower() + " " + str(err.get("message") or "").lower()
    except Exception:
        pass
    quota_markers = (
        "insufficient_quota", "insufficient quota", "quota exceeded", "quota_exceeded",
        "exceeded your current quota", "billing", "balance", "余额", "额度", "欠费",
        "credit", "spending limit", "充值",
    )
    if code == 402 or any(w in low for w in quota_markers):
        kind = "quota"
    elif code == 429:
        kind = "rate_limit"
    elif code in (401, 403):
        kind = "auth"
    elif code == 404:
        kind = "model_or_url"
    elif code == 408:
        kind = "timeout"
    elif 400 <= code < 500:
        kind = "request"
    elif code >= 500:
        kind = "server"
    else:
        kind = "http"
    tips = {
        400: "请求格式不对",
        401: "API Key 无效或没有权限",
        402: "账户余额不足",
        403: "API Key 被拒绝访问",
        404: "接口地址或模型名不对",
        408: "请求超时",
        429: "请求太频繁或额度已用完",
        500: "服务端内部错误",
        502: "上游服务暂时不可用",
        503: "服务暂时不可用",
    }
    msg = f"HTTP {code}：{tips.get(code, '请求失败')}"
    if detail:
        msg += f"（{detail[:180]}）"
    return msg, kind


def _open_json(url, provider, timeout, data=None):
    """发请求并解析 JSON；永不把 Authorization 放进错误文本。"""
    body = None
    if data is not None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=_headers(provider),
                                 method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        msg, kind = _http_error(e)
        raise ProviderError(msg, error_kind=kind, http_status=getattr(e, "code", None)) from e
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise ProviderError(f"请求超时（{timeout:g} 秒）", error_kind="timeout") from e
        raise ProviderError(f"连接不到 {provider.get('name') or '模型服务'}：{reason}", error_kind="network") from e
    except (TimeoutError, socket.timeout) as e:
        raise ProviderError(f"请求超时（{timeout:g} 秒）", error_kind="timeout") from e
    except OSError as e:
        raise ProviderError(f"连接失败：{e}", error_kind="network") from e
    try:
        return json.loads(raw)
    except ValueError as e:
        raise ProviderError("服务器返回的不是 JSON，可能 Base URL 填错了。", error_kind="format") from e


def _openai_models_url(provider):
    base = _base(provider)
    if not base:
        return ""
    if base.endswith("/chat/completions"):
        base = base[: -len("/chat/completions")]
    return base + "/models"


def _openai_chat_url(provider):
    base = _base(provider)
    if not base:
        raise ProviderError("还没有填写 API 地址（Base URL）。", error_kind="config")
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def probe(provider, timeout=5.0):
    """轻量探测。返回 {'ok': bool, 'message': str}，不抛异常。"""
    kind = provider.get("kind", "openai")
    try:
        if kind == "ollama":
            base = _base(provider)
            if not base:
                return {"ok": False, "message": "还没有填写 Ollama 地址。"}
            want = str(provider.get("model") or "").strip()
            obj = _open_json(base + "/api/tags", provider, timeout)
            names = [m.get("name", "") for m in (obj.get("models") or [])]
            if want and not any(n == want or n.startswith(want + ":") for n in names):
                return {"ok": False, "message": f"Ollama 在线，但没有找到模型 {want}。现有：{', '.join(names[:4]) or '无'}"}
            return {"ok": True, "message": f"本地 Ollama 就绪 · {want or '默认模型'}",
                    "models": names}
        # OpenAI 兼容：GET /models
        if not _base(provider):
            return {"ok": False, "message": "还没有填写 API 地址（Base URL）。"}
        if not str(provider.get("model") or "").strip():
            return {"ok": False, "message": "还没有填写模型名称。"}
        key = str(provider.get("api_key") or "").strip()
        if not key and not is_local(provider):
            return {"ok": False, "message": "云端服务还没有填写 API Key。"}
        url = _openai_models_url(provider)
        try:
            obj = _open_json(url, provider, timeout)
        except ProviderError as e:
            if "404" in str(e):
                # 某些兼容网关不提供 /models；不把这种情况判成云端不可用
                return {"ok": True, "message": f"接口地址可达（该服务未提供模型列表接口）· {provider.get('model')}"}
            raise
        data = obj.get("data") if isinstance(obj, dict) else None
        names = [x.get("id", "") for x in data if isinstance(x, dict)] if isinstance(data, list) else []
        return {"ok": True, "message": f"{provider_label(provider)}服务可用 · {provider.get('model')}",
                "models": names}
    except ProviderError as e:
        return {"ok": False, "message": str(e)}
    except Exception as e:
        return {"ok": False, "message": f"连接测试失败：{e}"}


def _with_images_for_openai(messages, images):
    """把图片作为 data URL 追加到最后一条 user 消息（OpenAI Chat 兼容格式）。"""
    if not images:
        return messages
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            content = out[i].get("content", "")
            parts = list(content) if isinstance(content, list) else [
                {"type": "text", "text": str(content)}]
            for b64 in images:
                s = str(b64)
                url = s if s.startswith("data:") else "data:image/png;base64," + s
                parts.append({"type": "image_url",
                              "image_url": {"url": url}})
            out[i]["content"] = parts
            break
    return out


def _with_images_for_ollama(messages, images):
    """Ollama /api/chat 的图片放在最后一条 user 消息的 images 数组里（纯 base64）。"""
    if not images:
        return messages
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            out[i]["images"] = [str(x).split(",", 1)[1] if str(x).startswith("data:") and "," in str(x) else str(x)
                                for x in images]
            break
    return out


def _unload_ollama(base, p, model):
    try:
        _open_json(base.rstrip("/") + "/api/generate", p, 15.0,
                   {"model": model, "keep_alive": 0})
    except Exception:
        pass


def _ask_ollama(messages, p, images=None):
    base = _base(p)
    if not base:
        raise ProviderError("还没有填写 Ollama 地址。", error_kind="config")
    model = str(p.get("model") or "").strip()
    if not model:
        raise ProviderError("还没有填写模型名称。", error_kind="config")
    timeout = _num(p.get("timeout"), 180, float)
    options = {
        "temperature": _num(p.get("temperature"), 0.65, float),
        "num_predict": _num(p.get("max_tokens"), 300, int),
        "top_p": 0.9,
        "num_ctx": _num(p.get("num_ctx"), 2048, int),
    }
    # 可选：固定让某类本地角色（如开启日语语音时的记忆管理员）只跑 CPU，
    # 不与 GPU 上的语音合成抢那 8GB 显存。Ollama 的 num_gpu=0 表示全部放 CPU。
    gpu_mode = p.get("num_gpu")
    if gpu_mode is not None:
        try:
            options["num_gpu"] = max(0, int(gpu_mode))
        except (TypeError, ValueError):
            gpu_mode = None
    body = {
        "model": model,
        "messages": _with_images_for_ollama(messages, images),
        "stream": False,
        "options": options,
    }
    # 只有真正连到本机回环地址的 Ollama 才走这把本地锁；不认识的远程服务不冒充本地。
    lock_ctx = _LOCAL_LOCK if is_local(p) else threading.RLock()
    with lock_ctx:
        base_key = base.rstrip("/")
        if is_local(p) and _LOCAL_LOADED.get("model"):
            same = (_LOCAL_LOADED.get("base") == base_key
                    and _LOCAL_LOADED.get("model") == model
                    and _LOCAL_LOADED.get("gpu_mode") == gpu_mode)
            if not same:
                _unload_ollama(_LOCAL_LOADED.get("base") or base_key, p,
                               _LOCAL_LOADED["model"])
                _LOCAL_LOADED.clear()
        t0 = time.time()
        obj = _open_json(base + "/api/chat", p, timeout, body)
        if is_local(p):
            _LOCAL_LOADED.update({"base": base_key, "model": model,
                                  "gpu_mode": gpu_mode})
        ans = ((obj.get("message") or {}).get("content") or "").strip()
        if not ans:
            raise ProviderError("Ollama 返回了空回答。", error_kind="empty_response")
        ec = obj.get("eval_count", 0) or 0
        ed = obj.get("eval_duration", 0) or 0
        returns = {
            "answer": ans,
            "model": model,
            "provider": p.get("name") or "本地 Ollama",
            "provider_id": p.get("id"),
            "provider_label": provider_label(p),
            "is_cloud": not is_local(p),
            "tokens": ec,
            "prompt_tokens": obj.get("prompt_eval_count", 0) or 0,
            "total_tokens": (obj.get("prompt_eval_count", 0) or 0) + ec,
            "tokens_per_sec": round(ec / (ed / 1e9), 1) if ed and ec else None,
            "seconds": round(time.time() - t0, 2),
            # Ollama 在达到 num_predict 上限时会返回 done_reason="length"。
            # 记忆整理用它区分「模型只想说这么多」和「JSON 被截断了」。
            "finish_reason": obj.get("done_reason") or ("stop" if obj.get("done") else ""),
        }
        return returns


def _ask_openai(messages, p, images=None):
    url = _openai_chat_url(p)
    model = str(p.get("model") or "").strip()
    if not model:
        raise ProviderError("还没有填写模型名称。", error_kind="config")
    if not str(p.get("api_key") or "").strip() and not is_local(p):
        raise ProviderError("云端服务还没有填写 API Key。请在设置里填写后再试。", error_kind="config")
    timeout = _num(p.get("timeout"), 120, float)
    body = {
        "model": model,
        "messages": _with_images_for_openai(messages, images),
        "temperature": _num(p.get("temperature"), 0.65, float),
        "max_tokens": _num(p.get("max_tokens"), 500, int),
        "stream": False,
    }
    t0 = time.time()
    obj = _open_json(url, p, timeout, body)
    try:
        choice = obj["choices"][0]
        content = (choice.get("message") or {}).get("content") or ""
        if isinstance(content, list):
            content = "".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in content)
    except (KeyError, IndexError, TypeError):
        raise ProviderError("接口返回格式不标准：没有 choices[0].message.content。", error_kind="format")
    ans = str(content).strip()
    if not ans:
        raise ProviderError("接口返回了空回答。", error_kind="empty_response")
    usage = obj.get("usage") or {}
    completion = usage.get("completion_tokens", 0) or 0
    prompt_tokens = usage.get("prompt_tokens", 0) or 0
    seconds = round(time.time() - t0, 2)
    return {
        "answer": ans,
        "model": model,
        "provider": p.get("name") or "OpenAI 兼容服务",
        "provider_id": p.get("id"),
        "provider_label": provider_label(p),
        "is_cloud": not is_local(p),
        "tokens": completion,
        "prompt_tokens": prompt_tokens,
        "total_tokens": usage.get("total_tokens", completion + prompt_tokens) or 0,
        "tokens_per_sec": round(completion / seconds, 1) if completion and seconds > 0 else None,
        "seconds": seconds,
        "finish_reason": choice.get("finish_reason") if isinstance(choice, dict) else None,
    }


def _ask_provider(messages, p, images=None):
    if p.get("kind") == "ollama":
        return _ask_ollama(messages, p, images=images)
    return _ask_openai(messages, p, images=images)


def _record_usage(res, label):
    """把这次调用的 token 用量写进 runtime/usage_stats.json；统计失败不影响对话。"""
    try:
        import usage_stats
    except Exception:
        try:
            import importlib.util
            import sys as _sys
            spec = importlib.util.spec_from_file_location(
                "usage_stats", HERE / "usage_stats.py")
            usage_stats = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(usage_stats)
            _sys.modules["usage_stats"] = usage_stats
        except Exception:
            return
    try:
        usage_stats.record(res, label)
    except Exception:
        pass


def ask(messages, cfg=None, provider_id=None, images=None):
    """按 providers 数组的顺序（从上到下）调用；任何一条失败都自动尝试下一条。

    provider_id 仅供明确的单独诊断使用：给出时只测这一条，不走队列。
    返回值保留原有字段，并新增 attempts（按尝试顺序的每次结果）。
    """
    cfg = cfg if cfg is not None else ai_config.load_config()
    providers = list((cfg.get("providers") or []) if isinstance(cfg, dict) else [])
    if provider_id:
        queue = [p for p in providers if p.get("id") == provider_id]
        if not queue:
            raise ProviderError(f"找不到模型配置：{provider_id}", error_kind="config")
    else:
        queue = providers

    attempts = []
    skipped = []
    for idx, p in enumerate(queue):
        label = p.get("name") or p.get("id") or "未命名 API"
        problem = config_problem(p)
        if problem:
            skipped.append({"id": p.get("id"), "name": label, "reason": problem})
            continue
        if images and not ai_config.provider_supports_vision(p):
            skipped.append({"id": p.get("id"), "name": label,
                            "reason": "该模型未标记为支持图片输入"})
            continue
        t0 = time.time()
        try:
            res = _ask_provider(messages, p, images=images)
            success = {
                "id": p.get("id"), "name": label, "model": p.get("model"),
                "ok": True, "seconds": res.get("seconds", round(time.time() - t0, 2)),
                "error": None, "error_kind": None, "error_label": None,
            }
            trace = attempts + [success]
            res["attempts"] = trace
            res["skipped"] = skipped
            res["queue_index"] = idx + 1
            res["queue_total"] = len(queue)
            res["fallback_used"] = bool(attempts)
            if attempts:
                res["fallback_from_name"] = attempts[0]["name"]
                res["fallback_from_error"] = attempts[0]["error"]
            _record_usage(res, label)
            return res
        except Exception as e:
            kind = getattr(e, "error_kind", "unknown")
            attempts.append({
                "id": p.get("id"), "name": label, "model": p.get("model"),
                "ok": False, "seconds": round(time.time() - t0, 2),
                "error": str(e), "error_kind": kind,
                "error_label": error_kind_label(kind),
                "http_status": getattr(e, "http_status", None),
            })

    if not attempts:
        if skipped:
            details = "；".join(f"{s['name']}（{s['reason']}）" for s in skipped)
            if images:
                err = ProviderError("队列里没有可用的视觉模型：" + details,
                                    error_kind="vision_unsupported")
            else:
                err = ProviderError("队列里还没有填写完整的 API：" + details,
                                    error_kind="config")
        else:
            err = ProviderError("还没有可用的 API 队列，请打开设置添加 API。",
                                error_kind="config")
        err.attempts = attempts
        err.skipped = skipped
        raise err

    lines = [f"{i + 1}. {a['name']}：{a['error']}" for i, a in enumerate(attempts)]
    err = ProviderError("队列里的 API 都没能回答（已按顺序全部试过）：" + "；".join(lines),
                        error_kind="all_failed")
    err.attempts = attempts
    err.skipped = skipped
    raise err
