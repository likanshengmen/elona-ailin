# -*- coding: utf-8 -*-
"""L2D Stage API v1 的通用本机客户端（只依赖标准库）。

这里只负责：读取独立配置、检查地址/鉴权、查询桌宠能力、发送一个动作、
检查回执。艾琳的人设、提示词、情绪判断都不要写进这个模块，其他程序也可以
直接复用它。

安全边界：
* 只允许 http:// 的环回地址（127.0.0.0/8、::1、localhost），不走系统代理；
* 不跟随 HTTP 重定向，避免把 Authorization 带到别的主机；
* 所有网络错误、超时、非 2xx、非 JSON 都返回 {"ok": False, "error": ...}，
  不向调用方抛异常，也不在返回值/repr 里回显 token。
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit


DEFAULT_BASE_URL = "http://127.0.0.1:37650"
CONFIG_VERSION = 1
CONNECT_TIMEOUT = 0.3
REQUEST_TIMEOUT = 0.8
# 换肤要等桌宠把模型、贴图和动作都准备好，不能沿用普通查询的 0.8 秒。
# 桌宠会在 35 秒内给出结果或取消；这里多留 10 秒余量，接收最终回执。
MODEL_SWITCH_TIMEOUT = 45.0
MAX_RESPONSE_BYTES = 512 * 1024
MAX_CHOICES = 64
MAX_CHOICE_ID = 128
MAX_CHOICE_NAME = 48
MAX_TOKEN_CHARS = 4096
MAX_SKIN_ID = 128
SKIN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,127}$")
MAX_SPEECH_TEXT = 2000


def config_path():
    """项目里的用户配置：配置\\live2d_link.json（独立于 advisor_config.json）。"""
    return Path(__file__).resolve().parent.parent / "配置" / "live2d_link.json"


def default_config():
    return {
        "version": CONFIG_VERSION,
        "enabled": False,
        "base_url": DEFAULT_BASE_URL,
        "token": "",
        # 首次配对成功后记下本机桌宠的绝对路径，下次直接连接同一只桌宠。
        "pet_exe": "",
        # 只记用户选过的皮肤 id；空值表示不自动切换，由桌宠自己决定当前模型。
        "current_skin": "",
    }


def normalize_config(raw):
    """容错地把任意 JSON 值规整成配置文件结构；不抛异常。"""
    out = default_config()
    if not isinstance(raw, dict):
        return out
    # enabled 只认真正的布尔值，不把字符串 "false" 当成开启。
    if raw.get("enabled") is True:
        out["enabled"] = True
    url = raw.get("base_url")
    if isinstance(url, str) and url.strip():
        out["base_url"] = url.strip()[:2048]
    token = raw.get("token")
    if isinstance(token, str):
        out["token"] = token.strip()
    pet_exe = raw.get("pet_exe")
    if (isinstance(pet_exe, str) and pet_exe.strip()
            and len(pet_exe.strip()) <= 4096
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in pet_exe)):
        out["pet_exe"] = pet_exe.strip()
    out["current_skin"] = normalize_current_skin(raw.get("current_skin"))
    return out


def normalize_current_skin(value):
    """只接受桌宠皮肤 id 的字符集；空字符串=不保存选择，仍由桌宠决定当前值。"""
    if isinstance(value, str) and SKIN_ID_RE.match(value):
        return value
    return ""


def load_config(path=None):
    target = Path(path) if path is not None else config_path()
    try:
        with open(target, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError, TypeError):
        raw = None
    return normalize_config(raw)


def save_config(config, path=None):
    """原子写入。保留文件里已有的未知字段，方便以后向下兼容地加选项。"""
    target = Path(path) if path is not None else config_path()
    existing = {}
    try:
        with open(target, "r", encoding="utf-8") as f:
            old = json.load(f)
        if isinstance(old, dict):
            existing = old
    except (OSError, ValueError, TypeError):
        pass
    merged = dict(existing)
    source = config if isinstance(config, dict) else {}
    for key in ("version", "enabled", "base_url", "token", "pet_exe", "current_skin"):
        if key in source:
            merged[key] = source[key]
    merged.update(normalize_config(merged))
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(merged, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    return normalize_config(merged)


def _inspect_base_url(value):
    """校验地址，返回 (连接信息, 给用户看的原因)。"""
    if not isinstance(value, str) or not value.strip():
        return None, "请填写桌宠地址（例如 http://127.0.0.1:37650）。"
    text = value.strip().rstrip("/")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return None, "地址里不能包含空白或控制字符。"
    try:
        parts = urlsplit(text)
    except ValueError:
        return None, "桌宠地址格式不正确。"
    if parts.scheme.lower() != "http":
        return None, "只支持本机 http:// 地址（不支持外网或 https）。"
    if parts.username is not None or parts.password is not None:
        return None, "地址里不能包含用户名或密码。"
    if parts.query or parts.fragment:
        return None, "地址里不要带 ? 查询或 # 片段。"
    host = parts.hostname
    if not host:
        return None, "桌宠地址里缺少主机名。"
    try:
        port = parts.port
    except ValueError:
        return None, "端口应在 1~65535 之间。"
    if port is None:
        port = 80
    if not (1 <= port <= 65535):
        return None, "端口应在 1~65535 之间。"
    local = host.lower() == "localhost"
    if not local:
        try:
            local = ipaddress.ip_address(host).is_loopback
        except ValueError:
            local = False
    if not local:
        return None, "只允许连接本机地址（127.0.0.1、localhost 或 ::1）。"
    prefix = (parts.path or "").rstrip("/")
    if prefix and not prefix.startswith("/"):
        return None, "桌宠地址格式不正确。"
    return {"host": host, "port": port, "prefix": prefix}, ""


def base_url_problem(value):
    """给设置界面用的地址校验；合法返回空字符串。"""
    return _inspect_base_url(value)[1]


def token_problem(token):
    """给设置界面用的 token 校验；合法返回空字符串。"""
    if not isinstance(token, str) or not token.strip():
        return "请填写 token。"
    text = token.strip()
    if len(text) > MAX_TOKEN_CHARS:
        return "token 太长。"
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        return "token 不能包含换行或控制字符。"
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return "token 含有无法用于 HTTP 鉴权的字符。"
    return ""


def config_problem(config):
    """保存前校验：关闭时允许留空；开启时 token 留空表示交给桌宠管家自动配对。"""
    if not isinstance(config, dict):
        return "Live2D 配置格式不正确。"
    if not config.get("enabled"):
        return ""
    problem = base_url_problem(config.get("base_url"))
    if problem:
        return problem
    # 手动填写时仍检查格式；未填写则由 Live2DDirector 的调用方（军师开关）
    # 启动本机桌宠、读取它自动生成的一次性凭据。不会把空 token 发给网络。
    if not str(config.get("token") or "").strip():
        return ""
    return token_problem(config.get("token"))


def redact(text, token=""):
    """去掉文本里的 token / Authorization，只用于日志或状态消息。"""
    s = str(text or "")
    if isinstance(token, str) and token.strip():
        s = s.replace(token.strip(), "***")
    s = re.sub(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+", r"\1***", s)
    s = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+", r"\1***", s)
    return s


def _error(code, message, **extra):
    out = {"ok": False, "error": {"code": str(code), "message": str(message)}}
    out.update(extra)
    return out


def _safe_label(value, limit=64):
    if not isinstance(value, str):
        return ""
    cleaned = re.sub(r"[\x00-\x20\x7f]+", " ", value).strip()
    return cleaned[:limit]


def _normalize_choices(items):
    """只保留结构正确、id/name 都非空的选项；id、name 各取第一次出现的。"""
    out = []
    seen_ids = set()
    seen_names = set()
    if not isinstance(items, list):
        return out
    for item in items:
        if not isinstance(item, dict):
            continue
        ident = item.get("id")
        name = item.get("name")
        if not isinstance(ident, str) or not isinstance(name, str):
            continue
        ident = ident.strip()
        name = name.strip()
        if not ident or not name:
            continue
        if len(ident) > MAX_CHOICE_ID or len(name) > MAX_CHOICE_NAME:
            continue
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in ident + name):
            continue
        # 方括号会破坏协议里的标记边界；这种名字不能进入提示词。
        if "[" in name or "]" in name:
            continue
        if ident in seen_ids or name in seen_names:
            continue
        seen_ids.add(ident)
        seen_names.add(name)
        out.append({"id": ident, "name": name})
        if len(out) >= MAX_CHOICES:
            break
    return out


def _normalize_capabilities(obj):
    return {
        "protocol": "l2d-stage",
        "version": 1,
        "model": _safe_label(obj.get("model")) or "Live2D 桌宠",
        "expressions": _normalize_choices(obj.get("expressions")),
        "motions": _normalize_choices(obj.get("motions")),
    }


class Live2DLink:
    """一个配置快照对应一个连接对象；可以跨线程同时调用（每次请求独立连接）。"""

    def __init__(self, config=None, connect_timeout=CONNECT_TIMEOUT,
                 request_timeout=REQUEST_TIMEOUT, model_timeout=MODEL_SWITCH_TIMEOUT):
        self.config = normalize_config(config if config is not None else default_config())
        self.connect_timeout = float(connect_timeout)
        self.request_timeout = float(request_timeout)
        self.model_timeout = max(self.request_timeout, float(model_timeout))

    @classmethod
    def from_file(cls, path=None, **kwargs):
        return cls(load_config(path), **kwargs)

    def __repr__(self):
        token = self.config.get("token") or ""
        return ("Live2DLink(enabled=%r, base_url=%r, token=%r)"
                % (bool(self.config.get("enabled")), self.config.get("base_url"),
                   "***" if token else ""))

    __str__ = __repr__

    def public_config(self):
        """可安全展示/记录的摘要：只有是否填了 token，没有 token 本身。"""
        return {
            "enabled": bool(self.config.get("enabled")),
            "base_url": str(self.config.get("base_url") or ""),
            "has_token": bool(self.config.get("token")),
            "current_skin": str(self.config.get("current_skin") or ""),
        }

    def preflight(self):
        """未启用/缺 token/地址不合法都视为未连接，返回错误字典；可用返回 None。"""
        cfg = self.config
        if not cfg.get("enabled"):
            return _error("disabled", "Live2D 桌宠未启用。")
        parts, problem = _inspect_base_url(cfg.get("base_url"))
        if parts is None:
            return _error("invalid_endpoint", problem)
        token = cfg.get("token") or ""
        if not token:
            return _error("no_token", "未填写 Live2D 桌宠 token。")
        problem = token_problem(token)
        if problem:
            return _error("invalid_token", problem)
        return None

    # --------------------------------------------------------------- transport
    def _request_json(self, method, path, payload=None, timeout=None):
        """发一个本机请求。返回值不抛异常，且不含请求头。"""
        cfg = self.config
        token = cfg.get("token") or ""
        parts, problem = _inspect_base_url(cfg.get("base_url"))
        if parts is None:
            return _error("invalid_endpoint", problem)
        target = (parts["prefix"] or "") + path
        body = None
        headers = {
            "Accept": "application/json",
            "Connection": "close",
            "User-Agent": "ElonaAdvisor-Live2D/1",
            "Authorization": "Bearer " + token,
        }
        if payload is not None:
            try:
                body = json.dumps(payload, ensure_ascii=False,
                                  separators=(",", ":")).encode("utf-8")
            except (TypeError, ValueError):
                return _error("invalid_request", "无法编码要发送给桌宠的请求。")
            headers["Content-Type"] = "application/json; charset=utf-8"

        conn = None
        status = None
        started = time.monotonic()
        request_timeout = self.request_timeout if timeout is None else float(timeout)
        deadline = started + max(0.05, request_timeout)
        try:
            # http.client 直连，不读系统代理、不跟随重定向；Host 只能是环回地址。
            conn = http.client.HTTPConnection(
                parts["host"], parts["port"],
                timeout=min(max(0.05, self.connect_timeout), request_timeout))
            conn.connect()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout()
            if conn.sock is not None:
                conn.sock.settimeout(remaining)
            conn.request(method, target, body=body, headers=headers)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout()
            if conn.sock is not None:
                conn.sock.settimeout(remaining)
            resp = conn.getresponse()
            status = resp.status
            chunks = []
            total = 0
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise socket.timeout()
                if conn.sock is not None:
                    conn.sock.settimeout(remaining)
                want = min(65536, MAX_RESPONSE_BYTES + 1 - total)
                reader = getattr(resp, "read1", None)
                chunk = reader(want) if reader is not None else resp.read(want)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    return _error("response_too_large", "桌宠返回的数据过大。", status=status)
            raw = b"".join(chunks)
        except (socket.timeout, TimeoutError):
            return _error("timeout", "桌宠响应超时。", status=status)
        except ConnectionRefusedError:
            return _error("offline", "未连接到本机 Live2D 桌宠（连接被拒绝）。")
        except (OSError, http.client.HTTPException):
            # 不带底层异常原文，避免任何情况下把请求头信息带进日志。
            return _error("offline", "无法连接本机 Live2D 桌宠。")
        except Exception:
            return _error("offline", "连接本机 Live2D 桌宠时出现异常。")
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

        try:
            obj = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError):
            obj = None
            json_ok = False
        else:
            json_ok = True

        if not (200 <= status < 300):
            code = "http_%d" % status
            message = "桌宠返回 HTTP %d。" % status
            if isinstance(obj, dict) and isinstance(obj.get("error"), dict):
                err = obj["error"]
                srv_code = err.get("code")
                srv_msg = err.get("message")
                if isinstance(srv_code, str):
                    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "", srv_code)[:64]
                    if cleaned:
                        code = cleaned
                if isinstance(srv_msg, str) and srv_msg.strip():
                    message = redact(srv_msg.strip(), token)[:180]
            return _error(code, message, status=status)
        if not json_ok:
            return _error("invalid_json", "桌宠的回执不是合法 JSON。", status=status)
        if not isinstance(obj, dict):
            return _error("bad_response", "桌宠的回执不是 JSON 对象。", status=status)
        return {"ok": True, "status": status, "json": obj}

    @staticmethod
    def _object_error(obj, default_code, default_message, token):
        code = default_code
        message = default_message
        if isinstance(obj, dict) and isinstance(obj.get("error"), dict):
            err = obj["error"]
            srv_code = err.get("code")
            if isinstance(srv_code, str):
                cleaned = re.sub(r"[^A-Za-z0-9_.-]", "", srv_code)[:64]
                if cleaned:
                    code = cleaned
            srv_msg = err.get("message")
            if isinstance(srv_msg, str) and srv_msg.strip():
                message = redact(srv_msg.strip(), token)[:180]
        return {"code": code, "message": message}

    # ------------------------------------------------------------------- API
    def info(self):
        """查询能力。成功返回 {"ok": True, model, expressions, motions, ...}。"""
        pre = self.preflight()
        if pre is not None:
            return pre
        r = self._request_json("GET", "/v1/info")
        if not r.get("ok"):
            return r
        obj = r["json"]
        if obj.get("protocol") != "l2d-stage":
            return _error("protocol_error", "对方不是 L2D Stage v1 桌宠。",
                          status=r.get("status"))
        version = obj.get("version")
        if isinstance(version, bool) or version != 1:
            return _error("version_error", "桌宠接口版本不是 L2D Stage v1。",
                          status=r.get("status"))
        caps = _normalize_capabilities(obj)
        caps["ok"] = True
        caps["status"] = r.get("status")
        return caps

    def act(self, kind, target=None):
        """发送一个 expression / motion / reset；检查 2xx、ok:true 和 request_id 回执。"""
        pre = self.preflight()
        if pre is not None:
            return pre
        request_id = "elina-" + uuid.uuid4().hex
        if kind == "reset":
            payload = {"request_id": request_id, "type": "reset"}
        elif kind in ("expression", "motion"):
            if not isinstance(target, str) or not target.strip():
                return _error("invalid_request", "缺少要执行的桌宠目标。", request_id=request_id)
            target = target.strip()
            if len(target) > MAX_CHOICE_ID or any(ord(c) < 32 or ord(c) == 127 for c in target):
                return _error("invalid_request", "要执行的桌宠目标无效。", request_id=request_id)
            payload = {"request_id": request_id, "type": kind, "target": target}
        else:
            return _error("invalid_request", "只支持表情、动作和重置。", request_id=request_id)

        token = self.config.get("token") or ""
        r = self._request_json("POST", "/v1/actions", payload)
        if not r.get("ok"):
            out = {"ok": False, "request_id": request_id, "error": r["error"]}
            if "status" in r:
                out["status"] = r["status"]
            return out
        obj = r["json"]
        if obj.get("ok") is not True:
            err = self._object_error(obj, "action_rejected",
                                     "桌宠没有确认这次动作。", token)
            out = {"ok": False, "request_id": request_id, "error": err}
            out["status"] = r.get("status")
            return out
        if obj.get("request_id") != request_id:
            return _error("request_mismatch", "桌宠回执的 request_id 与请求不一致。",
                          request_id=request_id, status=r.get("status"))
        return {"ok": True, "request_id": request_id, "status": r.get("status")}

    # ----------------------------------------------------------- speech API
    def speak(self, text, audio_path=None, request_id=None, show_bubble=True):
        """把中文气泡正文和（可选的）本地 WAV 交给新版桌宠。

        这里只发送请求并校验回执，不播放文件、不改语音或 Live2D 的其余配置。
        三种用法共用此接口：
          * audio_path + show_bubble=True（默认）：气泡 + 语音；
          * audio_path + show_bubble=False：只播放语音，不显示气泡；
          * audio_path=None：只显示定时气泡，不播放语音。
        旧版桌宠没有 /v1/speech 时会返回 http_404 等普通错误，调用方可回退到
        本机 winsound 播放；不会把 token 或底层异常带进返回值。
        """
        pre = self.preflight()
        if pre is not None:
            return pre
        if request_id is None:
            request_id = "elina-speech-" + uuid.uuid4().hex
        if not isinstance(show_bubble, bool):
            return _error("invalid_request", "show_bubble 必须是布尔值。", request_id=request_id)
        if (not isinstance(request_id, str) or not request_id.strip()
                or len(request_id) > 128
                or any(ord(c) < 32 or ord(c) == 127 for c in request_id)):
            return _error("invalid_request", "说话请求编号无效。", request_id=request_id)
        if not isinstance(text, str) or not text.strip():
            return _error("invalid_request", "要显示的气泡正文不能为空。", request_id=request_id)
        text = text.strip()
        if len(text) > MAX_SPEECH_TEXT:
            return _error("invalid_request", "气泡正文不能超过 2000 个字符。",
                          request_id=request_id)
        if any((ord(c) < 32 and c not in "\n\r\t") or ord(c) == 127 for c in text):
            return _error("invalid_request", "气泡正文包含不可显示的控制字符。",
                          request_id=request_id)
        wav = None
        if audio_path is not None:
            if not isinstance(audio_path, str) or not audio_path.strip():
                return _error("invalid_request", "缺少要朗读的音频文件。", request_id=request_id)
            wav = audio_path.strip()
            if not os.path.isabs(wav) or Path(wav).suffix.lower() != ".wav":
                return _error("invalid_request", "朗读音频必须是本地 WAV 文件的绝对路径。",
                              request_id=request_id)
        if wav is None and not show_bubble:
            return _error("invalid_request", "不显示气泡时必须提供要朗读的音频文件。",
                          request_id=request_id)
        token = self.config.get("token") or ""
        payload = {"request_id": request_id, "text": text}
        if wav is not None:
            payload["audio_path"] = wav
        if not show_bubble:
            payload["show_bubble"] = False
        r = self._request_json("POST", "/v1/speech", payload)
        if not r.get("ok"):
            out = {"ok": False, "request_id": request_id, "error": r["error"]}
            if "status" in r:
                out["status"] = r["status"]
            return out
        obj = r["json"]
        if obj.get("ok") is not True:
            err = self._object_error(obj, "speech_failed",
                                     "桌宠没有确认这次朗读。", token)
            out = {"ok": False, "request_id": request_id, "error": err}
            out["status"] = r.get("status")
            return out
        if obj.get("request_id") != request_id:
            return _error("request_mismatch", "桌宠回执的 request_id 与请求不一致。",
                          request_id=request_id, status=r.get("status"))
        duration = obj.get("duration_s")
        if duration is not None and (isinstance(duration, bool)
                                      or not isinstance(duration, (int, float))
                                      or duration < 0):
            return _error("bad_response", "桌宠回执的音频时长不正确。",
                          request_id=request_id, status=r.get("status"))
        return {"ok": True, "request_id": request_id, "status": r.get("status"),
                "speech_id": obj.get("speech_id"),
                "duration_s": None if duration is None else float(duration)}

    def bubble(self, text, request_id=None):
        """只显示桌宠气泡、不播放语音（不需要本地 WAV）。"""
        return self.speak(text, None, request_id=request_id, show_bubble=True)

    def stop_speech(self):
        """如果桌宠正在朗读由军师送去的语音，就让它立刻停下。"""
        pre = self.preflight()
        if pre is not None:
            return pre
        r = self._request_json("POST", "/v1/speech/stop")
        if not r.get("ok"):
            return r
        obj = r["json"]
        if obj.get("ok") is not True or not isinstance(obj.get("stopped"), bool):
            return _error("speech_stop_rejected", "桌宠没有确认停止朗读。",
                          status=r.get("status"))
        return {"ok": True, "status": r.get("status"), "stopped": obj["stopped"]}

    def shutdown(self):
        """请求本机桌宠应用退出；不向任何非环回地址发送请求。"""
        pre = self.preflight()
        if pre is not None:
            return pre
        r = self._request_json("POST", "/v1/shutdown")
        if not r.get("ok"):
            return r
        obj = r["json"]
        if obj.get("ok") is not True or obj.get("request_id") != "pet-shutdown":
            return _error("shutdown_rejected", "桌宠没有确认关闭请求。", status=r.get("status"))
        return {"ok": True, "status": r.get("status")}

    def interactions(self, after=0):
        """只读取桌宠从 ``after`` 之后的鼠标手势；旧后端404时返回空列表。"""
        pre = self.preflight()
        if pre is not None:
            return pre
        try:
            after = max(0, int(after))
        except (TypeError, ValueError):
            after = 0
        r = self._request_json("GET", "/v1/interactions?after=%d" % after)
        if not r.get("ok"):
            code = r.get("error", {}).get("code")
            if r.get("status") == 404 or code == "interactions_unsupported":
                return {"ok": True, "status": r.get("status"), "latest": after, "events": []}
            return r
        obj = r["json"]
        latest, events = obj.get("latest"), obj.get("events")
        if obj.get("ok") is not True or not isinstance(latest, int) or isinstance(latest, bool) or latest < 0 \
                or not isinstance(events, list):
            return _error("interactions_rejected", "桌宠返回的互动事件格式不正确。", status=r.get("status"))
        clean = []
        for item in events:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int) or item["id"] <= after:
                continue
            if item.get("kind") not in ("poke", "pat", "drag"):
                continue
            zone = item.get("zone")
            # 新桌宠的细分部位；body/lower 仅兼容旧版桌宠仍可能上报的事件。
            if zone not in ("head", "face", "arm", "chest", "belly",
                            "thigh_root", "thigh", "calf", "foot",
                            "body", "lower"):
                zone = "body"
            try:
                ts = float(item.get("ts", 0))
                duration = max(0, min(60000, int(item.get("duration_ms", 0))))
                distance = max(0, min(10000, int(item.get("distance_px", 0))))
            except (TypeError, ValueError):
                continue
            clean.append({"id": item["id"], "kind": item["kind"], "zone": zone, "ts": ts,
                          "duration_ms": duration, "distance_px": distance})
        return {"ok": True, "status": r.get("status"), "latest": latest, "events": clean}

    # ------------------------------------------------------- skin catalog API
    @staticmethod
    def _normalize_skin_list(items):
        """结构不正确的皮肤列表整体拒绝，避免模型下拉框显示半份数据。"""
        if not isinstance(items, list):
            return None
        out = []
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                return None
            ident = item.get("id")
            name = item.get("name")
            if not isinstance(ident, str) or not SKIN_ID_RE.match(ident):
                return None
            if not isinstance(name, str) or not name.strip():
                return None
            name = _safe_label(name, MAX_CHOICE_NAME)
            if not name or ident in seen:
                return None
            seen.add(ident)
            out.append({"id": ident, "name": name})
        return out

    @staticmethod
    def _normalize_model_choice_list(items):
        """换肤回执中的表情/动作：id 允许中文名，不套用皮肤 id 的 ASCII 规则。"""
        if not isinstance(items, list):
            return None
        for item in items:
            if not isinstance(item, dict):
                return None
            ident, name = item.get("id"), item.get("name")
            if not isinstance(ident, str) or not isinstance(name, str):
                return None
        return _normalize_choices(items)

    def models(self):
        """查询桌宠支持的皮肤。旧后端（404 / models_unsupported）单独标记。

        其他网络/格式错误原样返回可读错误；调用方不应把它们当成“旧后端”。
        """
        pre = self.preflight()
        if pre is not None:
            return pre
        r = self._request_json("GET", "/v1/models")
        if not r.get("ok"):
            code = r.get("error", {}).get("code")
            if r.get("status") == 404 or code == "models_unsupported":
                return _error("models_unsupported", "当前桌宠不支持换肤。",
                              status=r.get("status"))
            return r
        obj = r["json"]
        if obj.get("ok") is not True:
            err = self._object_error(obj, "models_rejected",
                                     "桌宠没有返回可用的皮肤列表。",
                                     self.config.get("token") or "")
            return {"ok": False, "error": err, "status": r.get("status")}
        models = self._normalize_skin_list(obj.get("models"))
        current = obj.get("current")
        if models is None or not isinstance(current, str) or not SKIN_ID_RE.match(current):
            return _error("bad_response", "桌宠返回的皮肤列表格式不正确。",
                          status=r.get("status"))
        return {"ok": True, "status": r.get("status"), "current": current,
                "models": models}

    def select_model(self, model_id, request_id=None):
        """请求桌宠加载一个皮肤并等待其回执；不会抛异常或泄露 token。"""
        pre = self.preflight()
        if pre is not None:
            return pre
        if request_id is None:
            request_id = "elina-model-" + uuid.uuid4().hex
        if (not isinstance(request_id, str) or not request_id.strip()
                or len(request_id) > 128 or any(ord(c) < 32 or ord(c) == 127 for c in request_id)):
            return _error("invalid_request", "换肤请求编号无效。", request_id=request_id)
        if not isinstance(model_id, str) or not SKIN_ID_RE.match(model_id):
            return _error("invalid_request", "皮肤编号只能包含字母、数字和连字符。",
                          request_id=request_id)
        token = self.config.get("token") or ""
        r = self._request_json("POST", "/v1/model",
                               {"request_id": request_id, "model_id": model_id},
                               timeout=self.model_timeout)
        if not r.get("ok"):
            out = {"ok": False, "request_id": request_id, "error": r["error"]}
            if "status" in r:
                out["status"] = r["status"]
            return out
        obj = r["json"]
        if obj.get("ok") is not True:
            err = self._object_error(obj, "model_rejected",
                                     "桌宠没有确认这次换肤。", token)
            out = {"ok": False, "request_id": request_id, "error": err}
            out["status"] = r.get("status")
            return out
        if obj.get("request_id") != request_id:
            return _error("request_mismatch", "桌宠回执的 request_id 与请求不一致。",
                          request_id=request_id, status=r.get("status"))
        model = obj.get("model")
        if not isinstance(model, dict) or model.get("id") != model_id:
            return _error("bad_response", "桌宠回执的模型信息不正确。",
                          request_id=request_id, status=r.get("status"))
        name = model.get("name")
        if not isinstance(name, str) or not name.strip():
            return _error("bad_response", "桌宠回执的模型信息不正确。",
                          request_id=request_id, status=r.get("status"))
        valid_expressions = self._normalize_model_choice_list(model.get("expressions"))
        valid_motions = self._normalize_model_choice_list(model.get("motions"))
        if valid_expressions is None or valid_motions is None:
            return _error("bad_response", "桌宠回执的模型信息不正确。",
                          request_id=request_id, status=r.get("status"))
        return {"ok": True, "request_id": request_id, "status": r.get("status"),
                "model": {"id": model_id, "name": _safe_label(name, MAX_CHOICE_NAME),
                          "expressions": valid_expressions, "motions": valid_motions}}


def describe_error(result):
    """把连接层错误码转成一句简短的中文；不包含 token。"""
    if not isinstance(result, dict):
        return "未知状态"
    err = result.get("error") if not result.get("ok") else None
    code = err.get("code") if isinstance(err, dict) else ""
    labels = {
        "disabled": "未启用",
        "no_token": "未填写 token",
        "invalid_token": "token 无效",
        "invalid_endpoint": "地址无效",
        "offline": "桌宠未运行",
        "timeout": "桌宠响应超时",
        "invalid_json": "回执不是 JSON",
        "bad_response": "回执格式不对",
        "protocol_error": "接口不匹配",
        "version_error": "接口版本不匹配",
        "http_401": "token 未被接受",
        "http_403": "token 未被接受",
        "http_404": "接口不存在",
        "http_500": "桌宠内部错误",
        "action_rejected": "桌宠没有确认动作",
        "unknown_target": "桌宠没有这个目标",
        "request_mismatch": "回执编号不匹配",
        "invalid_request": "请求无效",
        "response_too_large": "回执过大",
        "shutdown_rejected": "桌宠没有确认关闭",
        "pet_missing": "没有找到艾琳桌宠",
        "launch_failed": "无法启动桌宠",
        "pet_start_failed": "桌宠启动超时",
        "pet_stop_failed": "桌宠没有响应关闭",
        "models_unsupported": "当前桌宠不支持换肤",
        "model_not_found": "没有找到这个皮肤",
        "model_not_ready": "桌宠还没准备好",
        "model_switching": "桌宠正在切换皮肤",
        "model_load_failed": "皮肤加载失败",
        "model_rejected": "桌宠没有确认换肤",
        "models_rejected": "桌宠没有返回皮肤列表",
        "speech_timeout": "桌宠没有及时开始朗读",
        "speech_cancelled": "朗读已停止",
        "speech_interrupted": "新的一句已经开始，上一条朗读被替换",
        "speech_failed": "桌宠暂时没法朗读",
        "speech_audio_not_found": "找不到语音文件",
        "speech_audio_invalid": "语音文件不是可用的 WAV",
        "speech_audio_too_large": "语音文件太大",
        "speech_stop_rejected": "桌宠没有确认停止朗读",
    }
    if code in labels:
        return labels[code]
    if code.startswith("http_"):
        return "桌宠返回错误"
    return "桌宠暂时不可用"
