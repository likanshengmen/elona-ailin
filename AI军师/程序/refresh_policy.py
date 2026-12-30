"""后台刷新节奏策略（纯标准库，无窗口/进程依赖，方便离线验证）。

走路时坐标和回合每步都变，但背包、附近人物、委托和地城地图不必跟着每一步
重读。HeavyRefreshGate 只回答“这一拍要不要重读慢层数据”，真正的内存读取
仍由 engine.AdvisorEngine 负责。
"""


class HeavyRefreshGate:
    """把慢层读取合并到 1.5 秒一拍，并在以下事件上立即刷新：

    - 首次连接 / 主动 force；
    - 地图、楼层、世界状态变化；
    - 买入商店画面的开关变化；
    - 走了一段之后停下来的第一拍（这样捡东西、交付委托不必等满 1.5 秒）；
    - 一直在走时，也至少每 1.5 秒刷新一次，避免雷达/背包饿死。

    ``due`` 只做判断并记住上一拍位置；调用方真正读完慢层后应调用
    ``mark_heavy``。这样读取失败时下一拍仍会重试，而不会误以为已经刷新。
    """

    def __init__(self, interval=1.5):
        self.interval = float(interval)
        self.reset()

    def reset(self):
        self._has_heavy = False
        self._last_heavy_at = None
        self._last_place = None
        self._last_shop = None
        self._prev_pos = None
        self._last_heavy_pos = None

    def due(self, now, *, place, position, shop_menu=None, force=False):
        """返回这一拍是否需要重读慢层；会记录当前坐标用于“停下即刷新”。"""
        if force or not self._has_heavy:
            self._prev_pos = position
            return True
        if place != self._last_place:
            self._prev_pos = position
            return True
        if shop_menu != self._last_shop:
            self._prev_pos = position
            return True
        if now - self._last_heavy_at >= self.interval:
            self._prev_pos = position
            return True
        # 上一拍和这一拍在同一格，而上一次慢层快照是在别处：说明刚刚停下。
        if (self._prev_pos is not None and position == self._prev_pos
                and position != self._last_heavy_pos):
            self._prev_pos = position
            return True
        self._prev_pos = position
        return False

    def mark_heavy(self, now, *, place, position, shop_menu=None):
        self._has_heavy = True
        self._last_heavy_at = float(now)
        self._last_place = place
        self._last_shop = shop_menu
        self._last_heavy_pos = position


def draw_signature(**parts):
    """HUD 重绘的轻量签名：任何会影响画面的输入变化都会得到新签名。"""
    return tuple(sorted((str(k), repr(v)) for k, v in parts.items()))
