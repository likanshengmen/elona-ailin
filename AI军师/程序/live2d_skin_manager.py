"""Live2D 皮肤列表与自动同步的小型状态机。

只在本机桌宠已连接时工作。所有网络请求都在 daemon 线程里完成，Tk 主线程
通过 tick() 推进一步并读取 snapshot()；本模块不写配置，也不猜皮肤 id：
下拉框能显示/选择什么，只取决于桌宠 GET /v1/models 的真实回执。
"""

from __future__ import annotations

import threading
import uuid

import live2d_link


class Live2DSkinManager:
    """管理“有哪些模型 / 当前是哪一个 / 自动应用保存的选择”。

    连接事件由 Director.is_connected() 的边沿推断（初次连接或重连都算一次）。
    一次连接期间只自动尝试一次，避免保存的皮肤不存在/加载失败时反复打扰；
    手动 refresh_models() 会清除这个限制，让用户在修好皮肤后再试。
    """

    def __init__(self, director, link_getter=None):
        self.director = director
        self._link_getter = link_getter or (lambda: getattr(director, "_link", None))
        self._cond = threading.Condition(threading.RLock())
        self._closed = False
        self._epoch = 0
        self._was_connected = False
        self._thread = None
        self._phase = "offline"       # offline/loading/ready/switching/error/unsupported
        self._supported = None        # None=未知; True=有换肤接口; False=旧后端
        self._models = []
        self._current = ""
        self._pending_model = ""
        self._queued_switch = ""
        self._events = []
        self._auto_attempted = False
        self._error_code = ""
        self._error_message = ""

    # ------------------------------------------------------------------ public
    def tick(self):
        """Tk 主线程调用；不阻塞。连接切换/读取完成后由下一次 tick 自动同步。"""
        with self._cond:
            if self._closed:
                return
            cfg = getattr(self.director, "config", None)
            enabled = bool(isinstance(cfg, dict) and cfg.get("enabled"))
            try:
                connected = bool(self.director.is_connected())
            except Exception:
                connected = False
            if not enabled:
                if self._phase != "disabled":
                    self._epoch += 1
                self._was_connected = False
                self._queued_switch = ""
                self._clear_connection_locked("disabled")
                return
            if not connected:
                if self._was_connected or self._phase in ("ready", "loading", "switching", "error"):
                    self._epoch += 1
                self._was_connected = False
                self._clear_connection_locked("offline")
                return
            if not self._was_connected:
                self._was_connected = True
                self._epoch += 1
                self._models = []
                self._current = ""
                self._pending_model = ""
                self._supported = None
                self._auto_attempted = False
                self._error_code = ""
                self._error_message = ""
                self._phase = "loading"
                self._start_probe_locked()
                return
            if self._phase == "ready":
                # 设置页点“保存设置”时，不能先把期望皮肤写进配置再等切换结果。
                # 先把要切换的 id 放这里；切换成功后才由主线程把真实 id 写回配置。
                if self._queued_switch:
                    wanted = self._queued_switch
                    self._queued_switch = ""
                    self._auto_attempted = True
                    if any(item.get("id") == wanted for item in self._models):
                        self._error_code = ""
                        self._error_message = ""
                        self._start_switch_locked(wanted, "manual")
                    else:
                        self._error_code = "model_not_found"
                        self._error_message = f"桌宠没有返回皮肤“{wanted}”，已保留当前皮肤。"
                        self._events.append({
                            "type": "switch_failed", "model_id": wanted,
                            "origin": "manual", "code": "model_not_found",
                            "message": self._error_message,
                        })
                    return
                if not self._auto_attempted:
                    self._auto_attempted = True
                    desired = live2d_link.normalize_current_skin(str(cfg.get("current_skin") or ""))
                    if desired and desired != self._current:
                        if any(item.get("id") == desired for item in self._models):
                            self._start_switch_locked(desired, "auto")
                        else:
                            self._error_code = "model_not_found"
                            self._error_message = f"已保存的皮肤“{desired}”不在桌宠返回的列表里，已保留当前皮肤。"
                            self._events.append({
                                "type": "switch_failed", "model_id": desired,
                                "origin": "auto", "code": "model_not_found",
                                "message": self._error_message,
                            })

    def refresh_models(self):
        """刷新按钮：只重新 GET 列表/current，不触发扫描，也不自动再次 POST。"""
        with self._cond:
            if self._closed:
                return False
            cfg = getattr(self.director, "config", None)
            if not isinstance(cfg, dict) or not cfg.get("enabled"):
                return False
            if not self.director.is_connected():
                return False
            if self._thread is not None and self._thread.is_alive():
                return False
            self._epoch += 1
            self._was_connected = True
            self._phase = "loading"
            self._error_code = ""
            self._error_message = ""
            # 刷新不是重连：它只负责重新读取后端列表与 current。需要再次尝试
            # 已保存的皮肤时，由用户重新选择并保存，或等下一次重连。
            self._auto_attempted = True
            self._pending_model = ""
            self._start_probe_locked()
            return True

    def request_switch(self, model_id):
        """给 UI/测试用的显式切换入口；不保存 current_skin（由设置页保存）。"""
        model_id = live2d_link.normalize_current_skin(model_id)
        with self._cond:
            if self._closed or self._phase != "ready":
                return False
            if not any(item.get("id") == model_id for item in self._models):
                self._error_code = "model_not_found"
                self._error_message = "桌宠没有返回这个皮肤。"
                return False
            self._auto_attempted = True
            self._error_code = ""
            self._error_message = ""
            return self._start_switch_locked(model_id, "manual")

    def queue_switch(self, model_id):
        """排入一次手动切换；真正的 POST 在下一轮 ready 的 tick 中进行。"""
        model_id = live2d_link.normalize_current_skin(model_id)
        if not model_id:
            return False
        with self._cond:
            if self._closed:
                return False
            self._queued_switch = model_id
            return True

    def take_events(self):
        """主线程取走仅供通知的事件（不包含 token）。"""
        with self._cond:
            out = list(self._events)
            self._events.clear()
            return out

    def close(self):
        with self._cond:
            self._closed = True
            self._epoch += 1

    def snapshot(self):
        with self._cond:
            cfg = getattr(self.director, "config", None)
            enabled = bool(isinstance(cfg, dict) and cfg.get("enabled"))
            try:
                connected = bool(self.director.is_connected())
            except Exception:
                connected = False
            return {
                "enabled": enabled,
                "connected": connected,
                "supported": self._supported,
                "phase": self._phase,
                "busy": self._phase in ("loading", "switching"),
                "models": [dict(item) for item in self._models],
                "current": self._current,
                "pending": self._pending_model,
                "queued": self._queued_switch,
                "desired": live2d_link.normalize_current_skin(
                    str(cfg.get("current_skin") or "") if isinstance(cfg, dict) else ""),
                "error_code": self._error_code,
                "error_message": self._error_message,
            }

    # ------------------------------------------------------------ locked helpers
    def _clear_connection_locked(self, phase):
        self._phase = phase
        self._supported = None if phase == "offline" else None
        self._models = []
        self._current = ""
        self._pending_model = ""
        self._auto_attempted = False
        self._error_code = ""
        self._error_message = ""
        self._thread = None

    def _start_probe_locked(self, clear_error=True):
        link = self._link_getter()
        if link is None:
            self._phase = "error"
            self._error_code = "unavailable"
            self._error_message = "尚未连接到桌宠连接对象。"
            return
        thread = threading.Thread(
            target=self._probe_worker, args=(self._epoch, link, bool(clear_error)),
            name="elina-l2d-models", daemon=True)
        self._thread = thread
        thread.start()

    def _start_switch_locked(self, model_id, origin):
        link = self._link_getter()
        if link is None or not hasattr(link, "select_model"):
            self._phase = "error"
            self._error_code = "models_unsupported"
            self._error_message = "当前桌宠不支持换肤。"
            return False
        self._phase = "switching"
        self._pending_model = model_id
        request_id = "elina-model-" + uuid.uuid4().hex
        thread = threading.Thread(
            target=self._switch_worker,
            args=(self._epoch, link, model_id, request_id, origin),
            name="elina-l2d-switch-model", daemon=True)
        self._thread = thread
        thread.start()
        return True

    # --------------------------------------------------------------- worker code
    def _probe_worker(self, epoch, link, clear_error):
        try:
            getter = getattr(link, "models", None)
            if not callable(getter):
                result = {"ok": False, "status": 404,
                          "error": {"code": "models_unsupported", "message": "当前桌宠不支持换肤。"}}
            else:
                result = getter()
        except Exception:
            result = {"ok": False,
                      "error": {"code": "unavailable", "message": "读取皮肤列表时出现异常。"}}
        with self._cond:
            if self._closed or epoch != self._epoch:
                return
            self._thread = None
            if isinstance(result, dict) and result.get("ok"):
                models = []
                for item in result.get("models") or []:
                    if (isinstance(item, dict) and isinstance(item.get("id"), str)
                            and isinstance(item.get("name"), str) and live2d_link.SKIN_ID_RE.match(item["id"])):
                        models.append({"id": item["id"], "name": item["name"]})
                self._models = models
                current = result.get("current")
                self._current = current if isinstance(current, str) else ""
                self._supported = True
                self._phase = "ready"
                if clear_error:
                    self._error_code = ""
                    self._error_message = ""
                return
            err = result.get("error") if isinstance(result, dict) else None
            err = err if isinstance(err, dict) else {}
            code = str(err.get("code") or "unavailable")
            message = str(err.get("message") or "读取皮肤列表失败。")
            if code == "models_unsupported" or (isinstance(result, dict) and result.get("status") == 404):
                self._supported = False
                self._models = []
                self._current = ""
                self._phase = "unsupported"
                self._error_code = code
                self._error_message = message
            else:
                if self._supported is not True:
                    self._supported = None
                self._phase = "error"
                if not clear_error and self._error_code:
                    self._error_message = self._error_message + "；刷新当前皮肤也失败：" + message
                else:
                    self._error_code = code
                    self._error_message = message

    def _switch_worker(self, epoch, link, model_id, request_id, origin):
        try:
            result = link.select_model(model_id, request_id)
        except Exception:
            result = {"ok": False,
                      "error": {"code": "model_load_failed", "message": "切换皮肤时出现异常。"}}
        refresh_director = False
        with self._cond:
            if self._closed or epoch != self._epoch:
                return
            self._thread = None
            self._pending_model = ""
            if isinstance(result, dict) and result.get("ok"):
                model = result.get("model") if isinstance(result.get("model"), dict) else {}
                self._current = str(model.get("id") or model_id)
                # 模型名以回执为准；列表里的名字也同步，避免下拉框仍显示旧名。
                for item in self._models:
                    if item.get("id") == self._current and isinstance(model.get("name"), str):
                        item["name"] = model["name"]
                self._phase = "ready"
                self._error_code = ""
                self._error_message = ""
                self._events.append({
                    "type": "switched",
                    "model_id": self._current,
                    "model_name": str(model.get("name") or self._current),
                    "origin": origin,
                })
                refresh_director = True
            else:
                err = result.get("error") if isinstance(result, dict) else None
                err = err if isinstance(err, dict) else {}
                self._error_code = str(err.get("code") or "model_load_failed")
                self._error_message = str(err.get("message") or "切换皮肤失败。")
                self._events.append({
                    "type": "switch_failed",
                    "model_id": model_id,
                    "origin": origin,
                    "code": self._error_code,
                    "message": self._error_message,
                })
                # 失败可能已回退默认/原皮肤；以随后 GET /v1/models 的真实 current 为准。
                self._phase = "loading"
                self._start_probe_locked(clear_error=False)
        if refresh_director:
            try:
                self.director.request_refresh(True)
            except Exception:
                pass


__all__ = ["Live2DSkinManager"]
