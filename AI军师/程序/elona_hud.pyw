# -*- coding: utf-8 -*-
"""艾琳 · 旅途 HUD 的独立调试入口。

日常使用：打开 AI军师，点顶栏的「旅途」小牌即可唤起 / 收起 HUD。
本文件保留原来的独立运行方式，便于不开军师时单独调试界面：
    pythonw elona_hud.pyw
或双击 AI军师\\启动艾琳HUD.bat
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from hud_window import main


if __name__ == "__main__":
    main()
