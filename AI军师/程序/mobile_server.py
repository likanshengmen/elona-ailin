#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""艾琳的手机聊天小服务（第二步：只开放给家里的局域网）。

- 服务线程长在军师进程里，只做 HTTP 收发；真正回答问题仍由军师主线程
  （AdvisorApp.ask）走同一份游戏状态、人设、记忆与中转站配置。
- 配置 host 写 "auto" 时，每次启动自动绑这台电脑当前的家庭内网 IPv4；
  找不到就退回 127.0.0.1。从不绑 0.0.0.0，也不接受公网地址。
- 手机主屏幕图标和 PWA 清单是公开的静态文件；不用口令也拿不到任何聊天内容。
- 口令单独保存在 配置/手机聊天.json，不写进日志；打开页面用的链接写在
  runtime/mobile_link.txt（# 后面的片段不会发给服务器）。
- 同一个地址连续猜错口令会临时锁定；成功一次就清零。
- 手机可以附带一张图片（截图/照片）。图片只认 JPG/PNG/WEBP，去掉拍摄信息、
  等比缩到最长边 MAX_IMAGE_SIDE 后存成 JPEG 放进 runtime/mobile_images；
  只有带口令的请求才能取图，旧图片随历史一起清理。
- 文字聊天只用标准库；图片处理用军师运行时本来就带的 Pillow。
"""
from __future__ import annotations

import base64
import binascii
import hmac
import http.server
import io
import ipaddress
import json
import re
import secrets
import socket
import threading
import time
import traceback
import urllib.parse
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
CONFIG_FILE = ROOT / "配置" / "手机聊天.json"
PAGE_FILE = HERE / "mobile_chat.html"
RUNTIME = ROOT / "runtime"

# 只放行下面几张公开的图标和清单；不接受任意文件名，避免变成文件下载器。
STATIC_FILES = {
    "/manifest.webmanifest": ("mobile_manifest.webmanifest", "application/manifest+json"),
    "/favicon.ico": ("mobile_icon.ico", "image/x-icon"),
    "/apple-touch-icon.png": ("mobile_apple_touch_icon.png", "image/png"),
    "/mobile_icon_192.png": ("mobile_icon_192.png", "image/png"),
    "/mobile_icon_512.png": ("mobile_icon_512.png", "image/png"),
    "/mobile_icon_maskable_512.png": ("mobile_icon_maskable_512.png", "image/png"),
}

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")
LAN_HOST_AUTO = "auto"
DEFAULT_PORT = 8765
MAX_QUEUE = 3
MAX_TEXT_CHARS = 2000
MAX_BODY_BYTES = 16 * 1024
MAX_UPLOAD_BODY_BYTES = 8 * 1024 * 1024   # /chat 上传图片时的请求体上限
MAX_IMAGE_BYTES = 5 * 1024 * 1024        # 解码后的原图上限
MAX_IMAGE_SIDE = 1600                    # 存下来的图最长边
IMAGE_KEEP = 30                          # 最多保留的历史图片张数
IMAGE_ID_RE = re.compile(r"[0-9a-f]{16}")
HISTORY_LIMIT = 200
AUTH_MAX_FAILS = 5
AUTH_FAIL_WINDOW_SEC = 300
AUTH_LOCK_SEC = 300
LAN_IPV4_NETWORKS = tuple(ipaddress.IPv4Network(n) for n in
                          ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def log_event(message):
    """只记运行信息（不接收口令/请求头），写 runtime/mobile_chat.log。"""
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        line = time.strftime("%Y-%m-%d %H:%M:%S") + " " + str(message) + "\n"
        with open(RUNTIME / "mobile_chat.log", "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def is_private_ipv4(value):
    """只认家庭局域网常用的 RFC 1918 私网 IPv4。"""
    try:
        addr = ipaddress.IPv4Address(str(value))
    except (ipaddress.AddressValueError, ValueError):
        return False
    return any(addr in net for net in LAN_IPV4_NETWORKS)


def _local_ipv4_addresses():
    """取本机 IPv4：默认路由出口（UDP connect 不发包）+ 主机名解析。"""
    ips = []
    for target in (("8.8.8.8", 80), ("1.1.1.1", 80)):
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.connect(target)
            ip = sock.getsockname()[0]
            if ip not in ips:
                ips.append(ip)
        except OSError:
            pass
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def detect_lan_ipv4():
    """选一个最像家庭 WiFi/有线的内网地址；找不到返回空字符串。"""
    def rank(ip):
        if ip.startswith("192.168."):
            return 0
        if ip.startswith("10."):
            return 1
        return 2

    candidates = [ip for ip in _local_ipv4_addresses() if is_private_ipv4(ip)]
    candidates.sort(key=lambda ip: (rank(ip), ipaddress.IPv4Address(ip)))
    return candidates[0] if candidates else ""


def choose_bind_host(configured):
    """根据配置选安全可绑定的地址，返回 (host, 退回回环地址的原因)。

    "auto" → 当前家庭内网 IPv4（找不到就 127.0.0.1）；
    回环地址 → 原样（localhost 归一成 127.0.0.1）；
    明确的私网 IPv4 且确实是本机地址 → 原样；
    其他（0.0.0.0、公网、别人的 IP）→ 127.0.0.1。
    """
    configured = str(configured or "").strip()
    if configured == LAN_HOST_AUTO:
        host = detect_lan_ipv4()
        if host:
            return host, ""
        return "127.0.0.1", "没找到可用的家庭局域网 IPv4"
    if configured in LOOPBACK_HOSTS:
        return ("127.0.0.1" if configured == "localhost" else configured), ""
    if is_private_ipv4(configured) and configured in _local_ipv4_addresses():
        return configured, ""
    return "127.0.0.1", "配置的地址 %r 不是这台电脑的内网地址" % configured


def load_or_create_config(path=None):
    """读取（或第一次生成）手机聊天配置，返回 (cfg, created, path)。"""
    path = Path(path) if path else CONFIG_FILE
    created = False
    cfg = None
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            cfg = None
    if not isinstance(cfg, dict):
        cfg = {}
        created = True
    changed = created
    if not isinstance(cfg.get("enabled"), bool):
        cfg["enabled"] = True
        changed = True
    host = cfg.get("host")
    if host is None:
        # 新配置默认：启动时自动找本机家庭内网地址。
        cfg["host"] = LAN_HOST_AUTO
        changed = True
    elif not (host == LAN_HOST_AUTO or host in LOOPBACK_HOSTS or is_private_ipv4(host)):
        # 第二步只允许自动内网、回环或家庭私网 IPv4；0.0.0.0/公网一律拒绝。
        cfg["host"] = "127.0.0.1"
        changed = True
    try:
        port = int(cfg.get("port", DEFAULT_PORT))
        if not (1024 <= port <= 65535):
            raise ValueError
    except (TypeError, ValueError):
        port = DEFAULT_PORT
        cfg["port"] = port
        changed = True
    token = cfg.get("token")
    if not isinstance(token, str) or len(token) < 24:
        token = secrets.token_urlsafe(32)
        cfg["token"] = token
        changed = True
    if changed or created:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            tmp.replace(path)
        except OSError:
            log_event("手机聊天配置写入失败: " + traceback.format_exc().strip().splitlines()[-1])
    return cfg, created, path


def _state_summary(app):
    """只给页面看的一点点实时状态，不包含密钥、身世或背包明细。"""
    try:
        st = getattr(app, "state", None)
        if not isinstance(st, dict):
            return None
        p = st.get("player") if isinstance(st.get("player"), dict) else {}
        return {
            "connected": True,
            "area": str(st.get("area_name") or ""),
            "turn": st.get("turn"),
            "date": str(st.get("date") or ""),
            "clock": str(st.get("clock") or ""),
            "hp": p.get("hp"), "max_hp": p.get("max_hp"),
            "mp": p.get("mp"), "max_mp": p.get("max_mp"),
            "gold": p.get("gold"), "level": p.get("level"),
            "slot": str(getattr(app, "active_slot", None) or ""),
        }
    except Exception:
        return None


class MobileChatServer:
    """挂在 AdvisorApp 上的手机聊天服务；所有方法线程安全。"""

    def __init__(self, app, *, config_path=None, page_path=None, runtime_dir=None,
                 host=None, port=None, log=log_event):
        self.app = app
        self.log = log or (lambda *_a, **_k: None)
        self._config_path = Path(config_path) if config_path else CONFIG_FILE
        self._page_path = Path(page_path) if page_path else PAGE_FILE
        self._runtime = Path(runtime_dir) if runtime_dir else RUNTIME
        self._host_override = host
        self._port_override = port
        self._httpd = None
        self._thread = None
        self._stopping = threading.Event()
        self._cond = threading.Condition()
        self._auth_lock = threading.Lock()
        self._auth_failures = {}
        self._auth_locked_until = {}
        self._pending = deque()
        self._jobs = {}
        self._history = []
        self._next_seq = 1
        self.enabled = False
        self.host = "127.0.0.1"
        self.port = DEFAULT_PORT
        self.token = ""
        self.url = ""
        self.link_file = self._runtime / "mobile_link.txt"
        self.history_file = self._runtime / "mobile_history.json"
        self.images_dir = self._runtime / "mobile_images"
        self._load_history()

    # ------------------------------------------------------------ 配置与入口
    def _read_config(self):
        cfg, created, _path = load_or_create_config(self._config_path)
        return cfg

    def _load_history(self):
        try:
            if self.history_file.exists():
                with open(self.history_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                msgs = data.get("messages") if isinstance(data, dict) else None
                if isinstance(msgs, list):
                    self._history = [m for m in msgs if isinstance(m, dict) and "seq" in m][-HISTORY_LIMIT:]
                try:
                    self._next_seq = max(1, int(data.get("next_seq") or 1)) if isinstance(data, dict) else 1
                except (TypeError, ValueError):
                    self._next_seq = 1
                if self._history:
                    self._next_seq = max(self._next_seq, int(self._history[-1].get("seq", 0)) + 1)
        except (OSError, ValueError):
            self._history = []
            self._next_seq = 1

    def _save_history_locked(self):
        try:
            self._runtime.mkdir(parents=True, exist_ok=True)
            tmp = self.history_file.with_name(self.history_file.name + ".tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"next_seq": self._next_seq, "messages": self._history[-HISTORY_LIMIT:]},
                          f, ensure_ascii=False)
            tmp.replace(self.history_file)
        except OSError:
            self.log("手机聊天历史写入失败: " + traceback.format_exc().strip().splitlines()[-1])

    def start(self):
        cfg = self._read_config()
        self.enabled = bool(cfg.get("enabled", True))
        if not self.enabled:
            self.log("手机聊天：配置 enabled=false，本机服务未启动")
            return False
        host, host_note = choose_bind_host(self._host_override or cfg.get("host") or "127.0.0.1")
        if host_note:
            self.log("手机聊天：" + host_note + "，改用 127.0.0.1")
        try:
            port = int(self._port_override if self._port_override is not None else cfg.get("port", DEFAULT_PORT))
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        self.host = host
        self.port = port
        self.token = str(cfg.get("token") or "")
        try:
            handler = self._make_handler()
            self._httpd = http.server.ThreadingHTTPServer((host, port), handler)
            self._httpd.daemon_threads = True
            self._httpd.mobile_server = self
            self._thread = threading.Thread(target=self._serve, name="elona-mobile-chat", daemon=True)
            self._thread.start()
        except OSError as e:
            self._httpd = None
            self.log("手机聊天服务启动失败（端口 %s）：%s" % (port, e))
            return False
        except Exception:
            self._httpd = None
            self.log("手机聊天服务启动异常: " + traceback.format_exc())
            return False
        self.url = "http://%s:%d/#t=%s" % (host, port, self.token)
        try:
            self._runtime.mkdir(parents=True, exist_ok=True)
            with open(self.link_file, "w", encoding="utf-8") as f:
                f.write(self.url + "\n")
        except OSError:
            pass
        where = "只绑本机回环地址" if host in LOOPBACK_HOSTS else "只绑这台电脑的内网地址"
        self.log("手机聊天已启动：http://%s:%d/ （%s，口令见配置，未写日志）" % (host, port, where))
        return True

    def _serve(self):
        try:
            self._httpd.serve_forever(poll_interval=0.25)
        except Exception:
            self.log("手机聊天服务线程异常: " + traceback.format_exc())

    def stop(self):
        self._stopping.set()
        httpd = self._httpd
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        with self._cond:
            self._pending.clear()
            self._cond.notify_all()
        self._httpd = None
        try:
            if self._thread is not None and self._thread.is_alive():
                self._thread.join(timeout=2.0)
        except Exception:
            pass
        self._thread = None

    # ------------------------------------------------------------ 队列与历史
    @staticmethod
    def _decode_image_payload(payload):
        """把手机发来的图片（data URL 或纯 base64）解成原始字节。"""
        s = str(payload or "").strip()
        if not s:
            raise ValueError("图片是空的。")
        if s.lower().startswith("data:"):
            if "," not in s:
                raise ValueError("图片格式不正确。")
            head, s = s.split(",", 1)
            if ";base64" not in head.lower():
                raise ValueError("图片格式不正确。")
        s = "".join(s.split())
        if not s:
            raise ValueError("图片是空的。")
        if len(s) > (MAX_IMAGE_BYTES // 3 + 1) * 4 + 16:
            raise ValueError("图片太大了，最多 %d MB。" % (MAX_IMAGE_BYTES // (1024 * 1024)))
        try:
            raw = base64.b64decode(s, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("图片数据不正确。")
        if not raw:
            raise ValueError("图片是空的。")
        if len(raw) > MAX_IMAGE_BYTES:
            raise ValueError("图片太大了，最多 %d MB。" % (MAX_IMAGE_BYTES // (1024 * 1024)))
        return raw

    def _store_image(self, payload):
        """校验并规范化一张图片，存成 <16位id>.jpg，返回图片 id。"""
        raw = self._decode_image_payload(payload)
        try:
            from PIL import Image, ImageOps
        except Exception:
            raise ValueError("这台电脑的军师缺少图片组件（Pillow），暂时不能看图。")
        try:
            with Image.open(io.BytesIO(raw)) as probe:
                fmt = str(probe.format or "").upper()
                probe.verify()
        except Exception:
            raise ValueError("这张图片打不开，请换一张 JPG、PNG 或 WebP 图片。")
        if fmt not in ("JPEG", "PNG", "WEBP"):
            raise ValueError("只支持 JPG、PNG、WebP 图片。")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                img.load()
                try:
                    img = ImageOps.exif_transpose(img)
                except Exception:
                    pass
                if img.mode in ("RGBA", "LA", "P"):
                    rgba = img.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[-1])
                    img = bg
                elif img.mode != "RGB":
                    img = img.convert("RGB")
                if max(img.size) > MAX_IMAGE_SIDE:
                    img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=86, optimize=True)
                body = buf.getvalue()
        except Exception:
            raise ValueError("这张图片处理失败，请换一张 JPG、PNG 或 WebP 图片。")
        image_id = secrets.token_hex(8)
        try:
            self.images_dir.mkdir(parents=True, exist_ok=True)
            target = self.images_dir / (image_id + ".jpg")
            tmp = self.images_dir / (image_id + ".jpg.tmp")
            tmp.write_bytes(body)
            tmp.replace(target)
        except OSError:
            raise ValueError("图片保存失败，电脑上可能磁盘满了或没有写入权限。")
        return image_id

    def image_file(self, image_id):
        """按 id 找已保存的图片文件；id 不合法或文件不存在返回 None。"""
        image_id = str(image_id or "")
        if not IMAGE_ID_RE.fullmatch(image_id):
            return None
        try:
            path = self.images_dir / (image_id + ".jpg")
            return path if path.is_file() else None
        except OSError:
            return None

    def _prune_images_locked(self):
        """只保留历史里最近 IMAGE_KEEP 张图，以及还在排队/回答中的图的文件。"""
        referenced = []
        for m in self._history:
            im = m.get("image")
            if im and str(im) not in referenced:
                referenced.append(str(im))
        keep = set(referenced[-IMAGE_KEEP:])
        for extra in list(self._jobs.values()) + list(self._pending):
            im = extra.get("image")
            if im:
                keep.add(str(im))
        try:
            if not self.images_dir.exists():
                return
            for f in self.images_dir.iterdir():
                if f.suffix.lower() == ".jpg" and f.stem not in keep:
                    try:
                        f.unlink()
                    except OSError:
                        pass
        except OSError:
            pass

    def submit_job(self, text, image=None):
        """手机 HTTP 线程调用：把问题排进队列，由军师主线程在 _drain 里领取。"""
        text = str(text or "").strip()
        if not text and not image:
            raise ValueError("先写下想问的话。")
        if len(text) > MAX_TEXT_CHARS:
            raise ValueError("问题太长了，最多 %d 字。" % MAX_TEXT_CHARS)
        image_id = self._store_image(image) if image else None
        try:
            with self._cond:
                if len(self._pending) >= MAX_QUEUE:
                    raise RuntimeError("排队的问题有点多，等艾琳答完这一轮再来。")
                if not text:
                    text = "给你看一张图片。"
                job = {"id": secrets.token_hex(8), "text": text, "created": time.time(),
                       "status": "queued"}
                if image_id:
                    job["image"] = image_id
                self._pending.append(job)
                self._jobs[job["id"]] = job
                return dict(job)
        except Exception:
            if image_id:
                try:
                    (self.images_dir / (image_id + ".jpg")).unlink()
                except OSError:
                    pass
            raise

    def take_next_job(self):
        """军师主线程调用：空闲时领一件最靠前的问题。"""
        with self._cond:
            if not self._pending:
                return None
            job = self._pending.popleft()
            job["status"] = "answering"
            out = dict(job)
            if out.get("image"):
                out["image_file"] = str(self.images_dir / (str(out["image"]) + ".jpg"))
            return out

    def finish_job(self, job_id, text=None, error=None, meta=""):
        """军师主线程调用：把一问一答落进手机端可见的对话历史。"""
        if not job_id:
            return
        with self._cond:
            job = self._jobs.pop(job_id, None)
            try:
                self._pending = deque(j for j in self._pending if j.get("id") != job_id)
            except Exception:
                pass
            if job is None:
                return
            now = time.strftime("%H:%M")
            for role, body, bad in (("user", job.get("text", ""), False),
                                    ("assistant", text if text is not None else (error or "没能回答。"), bool(error))):
                item = {"seq": self._next_seq, "role": role, "text": str(body or ""),
                        "at": now, "job_id": job_id, "error": bad}
                if role == "user" and job.get("image"):
                    item["image"] = str(job.get("image"))
                if role == "assistant" and meta:
                    item["meta"] = str(meta)
                self._history.append(item)
                self._next_seq += 1
            if len(self._history) > HISTORY_LIMIT:
                self._history = self._history[-HISTORY_LIMIT:]
            self._save_history_locked()
            self._prune_images_locked()
            self._cond.notify_all()

    def history_view(self, after=None, limit=30):
        with self._cond:
            if after is not None:
                items = [dict(m) for m in self._history if int(m.get("seq", 0)) > after]
            else:
                try:
                    limit = max(1, min(80, int(limit)))
                except (TypeError, ValueError):
                    limit = 30
                items = [dict(m) for m in self._history[-limit:]]
            return items

    def status_view(self):
        app = self.app
        busy = bool(getattr(app, "busy", False))
        mobile_busy = getattr(app, "_mobile_job", None) is not None
        with self._cond:
            waiting = len(self._pending)
        return {
            "busy": busy,
            "mobile_busy": mobile_busy,
            "waiting": waiting,
            "closing": bool(getattr(app, "_closing", False)),
            "state": _state_summary(app),
        }

    # ---------------------------------------------------------------- HTTP
    def _auth_gate(self, handler):
        """核对口令并限制同一地址连续猜错。

        返回 (是否通过, 还剩多少秒解锁)。同一地址在 5 分钟内错满 5 次，
        锁 5 分钟；锁定期间即使口令正确也先拒绝；成功一次就清空失败记录。
        """
        try:
            ip = str(handler.client_address[0])
        except Exception:
            ip = "unknown"
        now = time.time()
        with self._auth_lock:
            until = self._auth_locked_until.get(ip, 0.0)
            if until > now:
                return False, max(1, int(until - now + 0.999))
            if until:
                self._auth_locked_until.pop(ip, None)
        supplied = handler.headers.get("X-Elona-Token") or ""
        ok = False
        if self.token:
            try:
                ok = hmac.compare_digest(supplied.encode("utf-8"), self.token.encode("utf-8"))
            except Exception:
                ok = False
        if ok:
            with self._auth_lock:
                self._auth_failures.pop(ip, None)
                self._auth_locked_until.pop(ip, None)
            return True, 0
        now = time.time()
        locked = False
        with self._auth_lock:
            until = self._auth_locked_until.get(ip, 0.0)
            if until > now:
                return False, max(1, int(until - now + 0.999))
            recent = [t for t in self._auth_failures.get(ip, []) if now - t < AUTH_FAIL_WINDOW_SEC]
            recent.append(now)
            if len(recent) >= AUTH_MAX_FAILS:
                self._auth_locked_until[ip] = now + AUTH_LOCK_SEC
                self._auth_failures.pop(ip, None)
                locked = True
            else:
                self._auth_failures[ip] = recent
        if locked:
            self.log("手机聊天：同一地址连续输错口令 %d 次，暂时锁定 %d 秒" % (AUTH_MAX_FAILS, AUTH_LOCK_SEC))
            return False, AUTH_LOCK_SEC
        return False, 0

    def _make_handler(self):
        server_obj = self

        class Handler(http.server.BaseHTTPRequestHandler):
            server_version = "ElonaMobileChat/1.0"
            sys_version = ""

            # 不往控制台/日志里打印请求行与查询串（避免口令等意外落盘）
            def log_message(self, fmt, *args):
                return

            def _common_headers(self, content_type, length, cache_control="no-store"):
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(length))
                self.send_header("Cache-Control", cache_control)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                    "img-src 'self' data: blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")

            def _send_bytes(self, status, body, content_type, cache_control="no-store"):
                try:
                    self.send_response(status)
                    self._common_headers(content_type, len(body), cache_control)
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def _send_json(self, status, payload):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send_bytes(status, body, "application/json; charset=utf-8")

            def _unauthorized(self):
                self._send_json(401, {"ok": False, "error": "口令不对或还没输入口令。", "code": "unauthorized"})

            def _rate_limited(self, wait):
                self._send_json(429, {
                    "ok": False, "code": "rate_limited", "retryAfter": wait,
                    "error": "口令输错次数太多，请等 %d 秒再试。" % wait,
                })

            def _gate_auth(self):
                ok, wait = server_obj._auth_gate(self)
                if ok:
                    return True
                if wait:
                    self._rate_limited(wait)
                else:
                    self._unauthorized()
                return False

            def do_GET(self):
                try:
                    parsed = urllib.parse.urlsplit(self.path)
                    path = parsed.path
                    asset = STATIC_FILES.get(path)
                    if asset:
                        filename, content_type = asset
                        try:
                            body = (server_obj._page_path.parent / filename).read_bytes()
                        except OSError:
                            self._send_json(503, {"ok": False, "error": "手机图标或清单文件找不到。"})
                            return
                        self._send_bytes(200, body, content_type, cache_control="public, max-age=3600")
                        return
                    if path in ("/", "/index.html", "/mobile_chat.html"):
                        try:
                            body = server_obj._page_path.read_bytes()
                        except OSError:
                            self._send_json(503, {"ok": False, "error": "手机聊天页面 mobile_chat.html 找不到。"})
                            return
                        self._send_bytes(200, body, "text/html; charset=utf-8")
                        return
                    if path.startswith("/image/"):
                        if not self._gate_auth():
                            return
                        image_path = server_obj.image_file(path[len("/image/"):])
                        if image_path is None:
                            self._send_json(404, {"ok": False, "error": "这张图片已经不在了。"})
                            return
                        try:
                            body = image_path.read_bytes()
                        except OSError:
                            self._send_json(404, {"ok": False, "error": "这张图片已经不在了。"})
                            return
                        self._send_bytes(200, body, "image/jpeg", cache_control="private, max-age=3600")
                        return
                    if path == "/history":
                        if not self._gate_auth():
                            return
                        q = urllib.parse.parse_qs(parsed.query)
                        after = None
                        if "after" in q:
                            try:
                                after = max(0, int(q.get("after", ["0"])[0]))
                            except (TypeError, ValueError):
                                after = None
                        limit_raw = q.get("limit", ["30"])[0]
                        items = server_obj.history_view(after=after, limit=limit_raw)
                        status = server_obj.status_view()
                        if items:
                            next_seq = items[-1]["seq"]
                        elif after is not None:
                            next_seq = after
                        else:
                            with server_obj._cond:
                                next_seq = server_obj._next_seq - 1
                        self._send_json(200, {"ok": True, "messages": items, "nextSeq": next_seq, **status})
                        return
                    self._send_json(404, {"ok": False, "error": "没有这个地址。"})
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                except Exception:
                    try:
                        self._send_json(500, {"ok": False, "error": "服务内部出错，详见 runtime/mobile_chat.log。"})
                    except Exception:
                        pass
                    server_obj.log("手机聊天 GET 异常: " + traceback.format_exc())

            def do_POST(self):
                try:
                    parsed = urllib.parse.urlsplit(self.path)
                    if parsed.path != "/chat":
                        self._send_json(404, {"ok": False, "error": "没有这个接口。"})
                        return
                    if not self._gate_auth():
                        return
                    if server_obj._stopping.is_set() or getattr(server_obj.app, "_closing", False):
                        self._send_json(503, {"ok": False, "error": "军师正在关闭了。"})
                        return
                    try:
                        length = int(self.headers.get("Content-Length") or "0")
                    except ValueError:
                        length = 0
                    if length <= 0 or length > MAX_UPLOAD_BODY_BYTES:
                        self._send_json(400, {"ok": False, "error": "内容太大或为空（附图片时请控制在 5MB 以内）。"})
                        return
                    try:
                        data = json.loads(self.rfile.read(length).decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        self._send_json(400, {"ok": False, "error": "消息格式不正确。"})
                        return
                    text = data.get("text") if isinstance(data, dict) else ""
                    image = data.get("image") if isinstance(data, dict) else None
                    try:
                        job = server_obj.submit_job(text, image=image)
                    except ValueError as e:
                        self._send_json(400, {"ok": False, "error": str(e)})
                        return
                    except RuntimeError as e:
                        self._send_json(429, {"ok": False, "error": str(e)})
                        return
                    waiting = len(server_obj._pending)
                    self._send_json(200, {"ok": True, "jobId": job["id"], "waiting": waiting})
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
                except Exception:
                    try:
                        self._send_json(500, {"ok": False, "error": "服务内部出错，详见 runtime/mobile_chat.log。"})
                    except Exception:
                        pass
                    server_obj.log("手机聊天 POST 异常: " + traceback.format_exc())

            def do_OPTIONS(self):
                # 不需要跨站访问；明确拒绝，客户端同源即可。
                self._send_json(405, {"ok": False, "error": "不支持跨站请求。"})

            def do_HEAD(self):
                self._send_json(405, {"ok": False, "error": "不支持这个请求方式。"})

            def do_PUT(self):
                self._send_json(405, {"ok": False, "error": "不支持这个请求方式。"})

            def do_DELETE(self):
                self._send_json(405, {"ok": False, "error": "不支持这个请求方式。"})

        return Handler
