# -*- coding: utf-8 -*-
"""艾琳设置窗口。

参考 RimTalk v1.4.10 的页签式排版，按艾琳现有的能力重排为四页：
基本设置（API 队列）/ 提示词设置 / 上下文过滤器 / 自定义对话。
全部改动只在点「保存设置」后生效。
"""
from __future__ import annotations

import font_setup

import copy
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk

import ai_backend
import ai_config
import live2d_link
import memory_agent

BG = "#0d1117"
PANEL = "#171c24"
PANEL2 = "#222a35"
PANEL3 = "#314256"
LINE = "#3c4d60"
GOLD = "#e5b45c"
GOLD_SOFT = "#d4b57c"
TEXT = "#eef1f2"
MUTED = "#a7a9a7"
DIM = "#7d838c"
TEAL = "#6bd692"
ROSE = "#e36a63"
BLUE = "#52759b"
FONT = "Microsoft YaHei UI"      # 正文：主程序启动时改成思源黑体
FONT_T = "Microsoft YaHei UI"    # 标题/展示：改成鸿蒙黑体

TAB_ORDER = ("model", "prompt", "context", "dialogue", "voice")
TAB_LABELS = {
    "model": "基本设置",
    "prompt": "提示词设置",
    "context": "上下文过滤器",
    "dialogue": "自定义对话",
    "voice": "语言与语音",
}

# 上下文细分开关。总开关下面还能单独选哪些资料真的发给模型。
CONTEXT_BOOL_KEYS = (
    "include_state", "state_location", "state_vitals", "state_progress",
    "state_wealth", "state_conditions", "state_npcs", "state_shop",
    "include_inventory", "inventory_equipment", "inventory_details", "inventory_bag",
    "include_story", "story_ocr_notice", "include_lore",
    "include_history", "history_include_assistant",
)
CONTEXT_NUM_KEYS = ("history_turns", "history_turn_chars", "inventory_max_items", "story_max_chars")
CONTEXT_CHILDREN = {
    "state_location": "include_state", "state_vitals": "include_state",
    "state_progress": "include_state", "state_wealth": "include_state",
    "state_conditions": "include_state", "state_npcs": "include_state",
    "state_shop": "include_state",
    "inventory_equipment": "include_inventory", "inventory_details": "include_inventory",
    "inventory_bag": "include_inventory",
    "story_ocr_notice": "include_story",
    "history_include_assistant": "include_history",
}
_STANDARD_CTX = {
    "include_state": True, "state_location": True, "state_vitals": True,
    "state_progress": True, "state_wealth": True, "state_conditions": True,
    "state_npcs": True, "state_shop": True,
    "include_inventory": True, "inventory_equipment": True, "inventory_details": True,
    "inventory_bag": True, "inventory_max_items": 99,
    "include_story": True, "story_max_chars": 360, "story_ocr_notice": True,
    "include_lore": True,
    "include_history": True, "history_turns": 2, "history_turn_chars": 180,
    "history_include_assistant": True,
}


def _ctx_preset(**overrides):
    item = copy.deepcopy(_STANDARD_CTX)
    item.update(overrides)
    return item


# 上下文预设。喜欢自己勾选的旅人仍然可以直接改下面的每个开关。
CONTEXT_PRESETS = {
    "精简": _ctx_preset(include_inventory=False, inventory_equipment=False,
                        inventory_bag=False, inventory_details=False,
                        include_story=False, story_ocr_notice=False, include_lore=False,
                        include_history=False, history_include_assistant=False,
                        state_npcs=False, state_shop=False, history_turns=0),
    "标准": _ctx_preset(),
    "全面": _ctx_preset(history_turns=6, history_turn_chars=300, story_max_chars=600),
}
CONTEXT_PRESET_HINTS = {
    "精简": ("为本地小模型优化 · 用最少的 token", "只发实时状态；不放行囊、OCR、历史、原文。"),
    "标准": ("适合本地/云端的均衡档", "状态、行囊、剧情、原文、最近 2 轮；细项全开。"),
    "全面": ("给大上下文模型的最大细节", "全部资料，并带最近 6 轮对话；历史与剧情分字量更大。"),
    "自定义": ("自己决定每一项", "直接勾选页面下方的资料开关。"),
}
CONTEXT_ITEMS = (
    ("include_state", "实时状态", "位置、回合、HP/MP/SP、金币、等级"),
    ("include_inventory", "行囊与装备", "身上装备、背包物品和数量"),
    ("include_story", "当前剧情/对白", "从游戏画面 OCR 读到的最近文字"),
    ("include_lore", "城市历史/原文", "与当前城市、问题相关的本地游戏文本"),
    ("include_history", "最近对话历史", "把最近 N 轮一问一答一并带给模型"),
)

# 供应商快捷预设（只预填 Base URL / 模型名，是否可用以你的账户为准）。
# 全部走现有的 OpenAI 兼容适配器；模型名、地址都能在下拉后继续手改。
PROVIDER_PRESETS = {
    "本地 Ollama": {"name": "本地 Ollama", "kind": "ollama",
                     "base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"},
    "Claude": {"name": "Claude", "kind": "openai",
                "base_url": "https://api.anthropic.com/v1", "model": "claude-sonnet-4-5"},
    "OpenAI": {"name": "OpenAI", "kind": "openai",
                "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "DeepSeek": {"name": "DeepSeek", "kind": "openai",
                  "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "Grok": {"name": "Grok (xAI)", "kind": "openai",
             "base_url": "https://api.x.ai/v1", "model": "grok-3-mini"},
    "GLM (智谱)": {"name": "GLM (智谱)", "kind": "openai",
                    "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-flash"},
    "GLM (Coding)": {"name": "GLM (Coding)", "kind": "openai",
                      "base_url": "https://open.bigmodel.cn/api/coding/paas/v4", "model": "glm-4.6"},
    "OpenRouter": {"name": "OpenRouter", "kind": "openai",
                    "base_url": "https://openrouter.ai/api/v1", "model": "openrouter/auto"},
    "Alibaba (Intl)": {"name": "Alibaba (Intl)", "kind": "openai",
                        "base_url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
                        "model": "qwen-plus"},
    "Alibaba (CN)": {"name": "Alibaba (CN)", "kind": "openai",
                      "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                      "model": "qwen-plus"},
    "Moonshot": {"name": "Moonshot (Kimi)", "kind": "openai",
                  "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k"},
    "OpenCode Zen": {"name": "OpenCode Zen", "kind": "openai",
                      "base_url": "https://opencode.ai/zen/v1", "model": "grok-code"},
    "OpenCode Go": {"name": "OpenCode Go", "kind": "openai",
                     "base_url": "https://opencode.ai/zen/go/v1", "model": "glm-5"},
    "Google": {"name": "Google Gemini", "kind": "openai",
                "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                "model": "gemini-2.5-flash"},
    "Player2": {"name": "Player2", "kind": "openai",
                 "base_url": "https://api.player2.game/v1", "model": "web-api"},
    "自定义": {"name": "自定义 API", "kind": "openai", "base_url": "", "model": ""},
}
PROVIDER_PRESET_ORDER = tuple(PROVIDER_PRESETS)
# 这些预设的默认模型支持图片输入；其余预设默认不支持，用户可在下方勾选纠正。
for _vk in ("Claude", "OpenAI", "Google"):
    PROVIDER_PRESETS[_vk]["supports_vision"] = True


def _btn(parent, text, command, accent=False, **kw):
    bg = GOLD if accent else PANEL2
    fg = "#142138" if accent else GOLD_SOFT
    return tk.Button(parent, text=text, command=command, bg=bg, fg=fg,
                     activebackground="#ffe4a6" if accent else PANEL3,
                     activeforeground="#142138" if accent else GOLD,
                     relief="flat", bd=0, padx=12, pady=6,
                     font=(FONT_T, 9, "bold") if accent else (FONT, 9),
                     cursor="hand2", **kw)


def _choice_card(parent, title, subtitle, command):
    """AI 连接类型的大按钮卡片（RimTalk 基本设置顶部的三个方块）。"""
    b = tk.Button(parent, text=f"{title}\n{subtitle}", command=command,
                  bg=PANEL2, fg=TEXT, activebackground=PANEL3, activeforeground=GOLD,
                  relief="flat", bd=1, highlightthickness=0, cursor="hand2",
                  font=(FONT, 9), padx=10, pady=7, height=2)
    return b


class SettingsDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.cfg = copy.deepcopy(app.config) if getattr(app, "config", None) else ai_config.load_config()
        self.providers = copy.deepcopy(self.cfg.get("providers") or ai_config.default_providers())
        # 独立桌宠的小配置；与模型 API 队列无关，读写都走 live2d_link。
        self.l2d_cfg = live2d_link.load_config()
        self.selected_idx = self._index_of(self.cfg.get("active"))
        self.test_q = queue.Queue()
        self._testing = False
        self._alive = True
        self._active_tab = None
        self._ctx_custom_mode = False

        self.title("艾琳 · 模型与提示词设置")
        self.configure(bg=BG)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = min(1180, max(1000, sw - 80))
        h = min(900, max(780, sh - 70))
        x = max(10, (sw - w) // 2)
        y = max(20, (sh - h) // 2 - 15)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.minsize(1000, 760)
        self.transient(app.root)
        self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._close)

        self._init_style()
        self._build_shell()
        self._build_model_tab()
        self._build_prompt_tab()
        self._build_context_tab()
        self._build_dialogue_tab()
        self._build_voice_tab()
        self._refresh_skin_controls()
        self._load_provider()
        self._refresh_queue_list()
        self._load_prompt_form()
        self._load_dialogue_form()
        self._switch_tab("model")
        self.after(120, self._poll)
        try:
            self.grab_set()
            self.focus_set()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ utils
    def _index_of(self, provider_id):
        for i, p in enumerate(self.providers):
            if p.get("id") == provider_id:
                return i
        return 0

    def _init_style(self):
        try:
            st = ttk.Style(self)
            st.theme_use("clam")
            st.configure("Dark.TCombobox", fieldbackground=PANEL2, background=PANEL2,
                         foreground=TEXT, arrowcolor=GOLD, bordercolor=LINE,
                         lightcolor=LINE, darkcolor=LINE, insertcolor=TEXT)
            st.map("Dark.TCombobox",
                   fieldbackground=[("readonly", PANEL2)],
                   foreground=[("readonly", TEXT)],
                   selectbackground=[("readonly", PANEL2)],
                   selectforeground=[("readonly", TEXT)])
        except Exception:
            pass

    def _close(self):
        self._alive = False
        try:
            self.grab_release()
        except Exception:
            pass
        self.destroy()

    # ------------------------------------------------------------------ shell
    def _build_shell(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=22, pady=(14, 4))
        left = tk.Frame(head, bg=BG)
        left.pack(side="left")
        tk.Label(left, text="艾琳 · ElonaPlus AI 军师", bg=BG, fg=GOLD,
                 font=(FONT_T, 16, "bold")).pack(anchor="w")
        tk.Label(left, text="设置  /  ElonaPlus 2.30 汉化版", bg=BG, fg=DIM,
                 font=(FONT, 8)).pack(anchor="w")
        _btn(head, "✕ 关闭", self._close).pack(side="right", pady=(4, 0))

        nav = tk.Frame(self, bg=BG)
        nav.pack(fill="x", padx=22, pady=(8, 0))
        self.tab_btns = {}
        for i, key in enumerate(TAB_ORDER):
            nav.grid_columnconfigure(i, weight=1, uniform="tabs")
            b = tk.Button(nav, text=TAB_LABELS[key],
                          command=lambda k=key: self._switch_tab(k),
                          bg=BG, fg=MUTED, activebackground=PANEL3,
                          activeforeground=GOLD, relief="flat", bd=0,
                          highlightthickness=1, highlightbackground=LINE,
                          padx=18, pady=10, font=(FONT_T, 11, "bold"),
                          cursor="hand2")
            b.grid(row=0, column=i, sticky="ew", padx=(0, 1))
            self.tab_btns[key] = b
        tk.Frame(self, bg=LINE, height=1).pack(fill="x", padx=22, pady=(4, 0))

        self.tab_holder = tk.Frame(self, bg=BG)

        foot = tk.Frame(self, bg=BG)
        foot.pack(side="bottom", fill="x", padx=22, pady=(0, 14))
        self.save_note = tk.Label(foot, text="改动只在点「保存设置」后生效。", bg=BG,
                                  fg=GOLD_SOFT, font=(FONT, 9), anchor="w",
                                  justify="left", wraplength=680)
        self.save_note.pack(side="left", fill="x", expand=True)
        _btn(foot, "取消", self._close).pack(side="right", padx=(8, 0))
        self.save_btn = _btn(foot, "保存设置", self._save, accent=True)
        self.save_btn.pack(side="right")
        # 先占住底部，再让中间页签用剩余空间（否则长内容会把按钮挤出窗口）。
        self.tab_holder.pack(fill="both", expand=True, padx=22, pady=(8, 4))

    def _switch_tab(self, key):
        if not hasattr(self, "model_tab"):
            return
        if key == getattr(self, "_active_tab", "model"):
            return
        self._store_current()
        for k in TAB_ORDER:
            frame = getattr(self, k + "_tab", None)
            if frame is not None and frame.winfo_manager():
                frame.pack_forget()
        target = getattr(self, key + "_tab")
        target.pack(fill="both", expand=True)
        for k, b in self.tab_btns.items():
            active = k == key
            b.configure(bg=PANEL2 if active else BG, fg=GOLD if active else MUTED,
                        highlightbackground=PANEL3 if active else LINE)
        self._active_tab = key

    # -------------------------------------------------------------- model tab
    def _build_model_tab(self):
        tab = tk.Frame(self.tab_holder, bg=BG)
        self.model_tab = tab

        # —— 顶部：选择 AI 连接（参考 RimTalk 的三张连接类型卡片）——
        choose = tk.Frame(tab, bg=BG)
        choose.pack(fill="x", pady=(0, 6))
        tk.Label(choose, text="选择 AI 连接", bg=BG, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        tk.Label(choose, text="    单击下面一类，会在下方队列中选中它；要新增请点「＋ 添加 API」",
                 bg=BG, fg=DIM, font=(FONT, 8)).pack(side="left", pady=(2, 0))
        cards = tk.Frame(tab, bg=BG)
        cards.pack(fill="x", pady=(0, 8))
        for i in range(3):
            cards.grid_columnconfigure(i, weight=1, uniform="choice")
        items = (
            ("本地 Ollama", "本地推理 · 无需 Key · 不花钱", "ollama"),
            ("DeepSeek 云端", "OpenAI 兼容 · 需要 API Key", "deepseek"),
            ("自定义 OpenAI 兼容", "OpenSilicon / OpenRouter / LM Studio 等", "openai_compat"),
        )
        for i, (title, sub, pid) in enumerate(items):
            c = _choice_card(cards, title, sub, lambda p=pid: self._select_connection(p))
            c.grid(row=0, column=i, sticky="ew", padx=(0, 4 if i < 2 else 0))

        top = tk.Frame(tab, bg=BG)
        top.pack(fill="x", pady=(2, 3))
        tk.Label(top, text="API 执行队列", bg=BG, fg=GOLD,
                 font=(FONT_T, 11, "bold")).pack(side="left")
        tk.Label(top, text="从上到下依次尝试 · 前一条失败会自动换下一条",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(10, 0), pady=(2, 0))

        self._queue_syncing = False
        qbox = tk.Frame(tab, bg=BG)
        qbox.pack(fill="x", pady=(2, 0))

        listwrap = tk.Frame(qbox, bg=BG)
        listwrap.pack(side="left", fill="both", expand=True)
        colhead = tk.Frame(listwrap, bg=PANEL3)
        colhead.pack(fill="x")
        tk.Label(colhead, text=" 队列   供应商 / 名称                 类型            模型                         状态",
                 bg=PANEL3, fg=MUTED, font=(FONT, 8), anchor="w").pack(fill="x", pady=2)
        self.queue_list = tk.Listbox(
            listwrap, height=4, bg=PANEL, fg=TEXT,
            selectbackground="#3a4f68", selectforeground=TEXT,
            highlightthickness=1, highlightbackground=LINE,
            relief="flat", bd=0, font=(FONT, 9), activestyle="none",
            exportselection=False)
        qscroll = tk.Scrollbar(listwrap, orient="vertical", command=self.queue_list.yview)
        self.queue_list.configure(yscrollcommand=qscroll.set)
        qscroll.pack(side="right", fill="y")
        self.queue_list.pack(side="left", fill="both", expand=True)
        self.queue_list.bind("<<ListboxSelect>>", self._queue_picked)

        qbtns = tk.Frame(qbox, bg=BG)
        qbtns.pack(side="left", padx=(8, 0), fill="y")
        _btn(qbtns, "↑ 上移", lambda: self._move_selected(-1)).pack(fill="x", pady=(0, 3))
        _btn(qbtns, "↓ 下移", lambda: self._move_selected(1)).pack(fill="x", pady=(0, 3))
        _btn(qbtns, "＋ 添加 API", self._add_provider).pack(fill="x", pady=(0, 3))
        _btn(qbtns, "删除选中", self._delete_provider).pack(fill="x")

        tk.Label(
            tab,
            text="如果启用了多个 API，系统会按顺序尝试；余额/额度用光、限流、超时、网络错误或空回答都会自动接下面的 API。未填完整的条目会显示「跳过」。",
            bg=BG, fg=DIM, font=(FONT, 8), justify="left", anchor="w").pack(fill="x", pady=(4, 5))

        form = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        form.pack(fill="x")
        form.grid_columnconfigure(1, weight=1)
        if not hasattr(self, "v_name"):
            self.v_preset = tk.StringVar(value="自定义")
            self.v_name = tk.StringVar()
            self.v_kind = tk.StringVar()
            self.v_url = tk.StringVar()
            self.v_model = tk.StringVar()
            self.v_key = tk.StringVar()
            self.v_temp = tk.StringVar()
            self.v_max = tk.StringVar()
            self.v_timeout = tk.StringVar()
            self.v_ctx = tk.StringVar()
            self.v_show_key = tk.BooleanVar(value=False)
            self.v_vision = tk.BooleanVar(value=False)

        def add_row(row, label, widget_factory):
            tk.Label(form, text=label, bg=PANEL, fg=MUTED, font=(FONT, 9),
                     anchor="w", width=18, justify="left").grid(
                         row=row, column=0, sticky="w", padx=(12, 4), pady=3)
            widget = widget_factory(form, row)
            widget.grid(row=row, column=1, sticky="ew", padx=(4, 12), pady=3)
            return widget

        def entry(var, show=None):
            def f(parent, row):
                e = tk.Entry(parent, textvariable=var, bg=PANEL2, fg=TEXT,
                             insertbackground=GOLD, relief="flat", bd=0,
                             font=(FONT, 10), show=show or "")
                e.configure(highlightthickness=1, highlightbackground=LINE,
                            highlightcolor=GOLD_SOFT)
                return e
            return f

        def preset_row(parent, row):
            cb = ttk.Combobox(parent, textvariable=self.v_preset, state="readonly",
                              values=PROVIDER_PRESET_ORDER, style="Dark.TCombobox",
                              font=(FONT, 9), width=30)
            cb.bind("<<ComboboxSelected>>", self._provider_preset_chosen)
            return cb

        add_row(0, "供应商 · 预设", preset_row)
        add_row(1, "配置名称 · 供应商", entry(self.v_name))

        def kind_row(parent, row):
            cb = ttk.Combobox(parent, textvariable=self.v_kind, state="readonly",
                              values=("ollama", "openai"), style="Dark.TCombobox",
                              font=(FONT, 9), width=18)
            return cb

        add_row(2, "类型 kind", kind_row)
        add_row(3, "API 地址 Base URL", entry(self.v_url))
        add_row(4, "模型名称 model", entry(self.v_model))
        key_entry = add_row(5, "API Key · 密钥", entry(self.v_key, show="•"))
        self.key_entry = key_entry
        show_key = tk.Checkbutton(form, text="显示 Key", variable=self.v_show_key,
                                  command=lambda: self.key_entry.configure(
                                      show="" if self.v_show_key.get() else "•"),
                                  bg=PANEL, fg=MUTED, selectcolor=PANEL2,
                                  activebackground=PANEL, activeforeground=GOLD,
                                  font=(FONT, 8), highlightthickness=0, bd=0)
        show_key.grid(row=6, column=1, sticky="w", padx=4, pady=(0, 3))

        nums = tk.Frame(form, bg=PANEL)
        nums.grid(row=7, column=0, columnspan=2, sticky="ew", padx=(12, 12), pady=(3, 3))
        for col in range(4):
            nums.grid_columnconfigure(col, weight=1, uniform="num")

        def num_box(col, title, var):
            f = tk.Frame(nums, bg=PANEL)
            f.grid(row=0, column=col, sticky="w", padx=(0, 12))
            tk.Label(f, text=title, bg=PANEL, fg=MUTED, font=(FONT, 8)).pack(anchor="w")
            e = tk.Entry(f, textvariable=var, width=11, bg=PANEL2, fg=TEXT,
                         insertbackground=GOLD, relief="flat", bd=0, font=(FONT, 9))
            e.configure(highlightthickness=1, highlightbackground=LINE,
                        highlightcolor=GOLD_SOFT)
            e.pack(pady=(2, 0))

        num_box(0, "temperature · 采样温度", self.v_temp)
        num_box(1, "max_tokens · 回答上限", self.v_max)
        num_box(2, "timeout · 超时（秒）", self.v_timeout)
        num_box(3, "num_ctx · Ollama 上下文", self.v_ctx)

        vision_cb = tk.Checkbutton(
            form, text="  该模型支持图片输入（勾选后「📷 看图片」按钮才可用）",
            variable=self.v_vision, bg=PANEL, fg=TEAL, selectcolor=PANEL2,
            activebackground=PANEL, activeforeground=GOLD, font=(FONT, 9),
            highlightthickness=0, bd=0, anchor="w")
        vision_cb.grid(row=8, column=1, sticky="w", padx=4, pady=(0, 4))
        tk.Label(form, text="图片输入能力", bg=PANEL, fg=MUTED, font=(FONT, 9),
                 anchor="w", width=18, justify="left").grid(
                     row=8, column=0, sticky="w", padx=(12, 4), pady=(0, 4))

        self.test_row = tk.Frame(tab, bg=BG)
        self.test_row.pack(fill="x", pady=(7, 0))
        self.test_btn = _btn(self.test_row, "测试选中连接", self._test_current)
        self.test_btn.pack(side="left")
        self.test_note = tk.Label(self.test_row, text="只会测试当前选中的 API，不会发送游戏状态。",
                                  bg=BG, fg=DIM, font=(FONT, 9), anchor="w",
                                  justify="left", wraplength=760)
        self.test_note.pack(side="left", padx=(10, 0), fill="x", expand=True)

        self.privacy_note = tk.Label(
            tab,
            text=("隐私提示：选择云端时，提问、实时状态、行囊、剧情和启用的资料会发到该云服务商。"
                  "API Key 只保存在本机 配置\\advisor_config.json（请勿分享这个文件）。"),
            bg=BG, fg=DIM, font=(FONT, 8), justify="left", anchor="w", wraplength=900)
        self.privacy_note.pack(fill="x", pady=(7, 0))

    # ------------------------------------------------------------- prompt tab
    def _build_prompt_tab(self):
        tab = tk.Frame(self.tab_holder, bg=BG)
        self.prompt_tab = tab
        body = tk.Frame(tab, bg=BG)
        body.pack(fill="both", expand=True)

        # 左侧：预设 / 条目列表（参考 RimTalk 的左侧栏）
        side = tk.Frame(body, bg=PANEL, width=224, highlightthickness=1,
                        highlightbackground=LINE)
        side.pack(side="left", fill="y", padx=(0, 10))
        side.pack_propagate(False)
        tk.Label(side, text="预设 · 提示词条目", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(anchor="w", padx=12, pady=(10, 4))
        self.prompt_items = tk.Listbox(side, bg=PANEL2, fg=TEXT, height=12,
                                       highlightthickness=1, highlightbackground=LINE,
                                       relief="flat", bd=0, font=(FONT, 9),
                                       selectbackground="#3a4f68", activestyle="none",
                                       exportselection=False)
        self.prompt_items.pack(fill="x", padx=10, pady=(0, 8))
        self.prompt_items.insert("end", "✓  艾琳默认提示词")
        self.prompt_items.selection_set(0)
        tk.Label(side,
                 text="这是发给模型的 System 提示词。\n"
                      "可用的动态资料会填进 {state}\n{inventory} {story} {lore}。\n"
                      "下方另有一层可单独编辑的性格提示词。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left").pack(anchor="w", padx=12)
        btns = tk.Frame(side, bg=PANEL)
        btns.pack(fill="x", padx=10, pady=(10, 4))
        _btn(btns, "恢复默认提示词", self._reset_prompt).pack(fill="x", pady=(0, 4))
        _btn(btns, "复制当前提示词", self._copy_prompt).pack(fill="x")
        tk.Label(side, text="提示词只保存在本机配置里。\n改完记得点底部「保存设置」。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left").pack(anchor="w", padx=12, pady=(8, 0))

        # 右侧：元数据条 + 大编辑框
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)
        meta = tk.Frame(right, bg=BG)
        meta.pack(fill="x", pady=(0, 4))
        for label, value in (("预设名称", "艾琳默认"), ("条目名称", "系统提示词"),
                             ("角色", "System"), ("位置", "开头")):
            box = tk.Frame(meta, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
            box.pack(side="left", fill="x", expand=True, padx=(0, 5))
            tk.Label(box, text=label, bg=PANEL, fg=DIM, font=(FONT, 8)).pack(anchor="w", padx=8, pady=(3, 0))
            tk.Label(box, text=value, bg=PANEL, fg=TEXT, font=(FONT, 9)).pack(anchor="w", padx=8, pady=(0, 4))
        _btn(meta, "帮助", self._prompt_help).pack(side="left", padx=(5, 0))

        head = tk.Frame(right, bg=BG)
        head.pack(fill="x", pady=(6, 3))
        tk.Label(head, text="系统提示词模板（可以直接改，保存在本机）", bg=BG, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")

        box = tk.Frame(right, bg=BG)
        box.pack(fill="both", expand=True)
        self.prompt_text = tk.Text(box, wrap="word", bg=PANEL, fg=TEXT, relief="flat",
                                   bd=0, font=(FONT, 9), padx=10, pady=8, height=10,
                                   spacing1=1, spacing3=2, insertbackground=GOLD,
                                   insertwidth=2, selectbackground="#2e4a70")
        scroll = tk.Scrollbar(box, orient="vertical", command=self.prompt_text.yview)
        self.prompt_text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.prompt_text.pack(side="left", fill="both", expand=True)

        phead = tk.Frame(right, bg=BG)
        phead.pack(fill="x", pady=(10, 3))
        tk.Label(phead, text="艾琳的性格提示词（独立一层，固定接在主提示词后面）", bg=BG, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        _btn(phead, "复制性格提示词", self._copy_personality).pack(side="right", padx=(5, 0))
        _btn(phead, "恢复默认性格提示词", self._reset_personality).pack(side="right")

        pbox = tk.Frame(right, bg=BG)
        pbox.pack(fill="both", expand=True)
        self.personality_text = tk.Text(pbox, wrap="word", bg=PANEL, fg=TEXT, relief="flat",
                                        bd=0, font=(FONT, 9), padx=10, pady=8, height=10,
                                        spacing1=1, spacing3=2, insertbackground=GOLD,
                                        insertwidth=2, selectbackground="#2e4a70")
        pscroll = tk.Scrollbar(pbox, orient="vertical", command=self.personality_text.yview)
        self.personality_text.configure(yscrollcommand=pscroll.set)
        pscroll.pack(side="right", fill="y")
        self.personality_text.pack(side="left", fill="both", expand=True)

        help_text = ("主提示词可用占位符：{state} 实时状态、{inventory} 行囊与装备、{story} 当前 OCR 文本、"
                     "{lore} 历史原文、{personality} 性格提示词；另有 {area} {turn} {date} {clock} {hp} {gold}。"
                     "主提示词不写 {personality} 时，性格层自动接在主提示词之后、补充对话与记忆之前；"
                     "性格层留空则暂时关闭这一层。对话历史由消息列表自动带入。")
        tk.Label(right, text=help_text, bg=BG, fg=DIM, font=(FONT, 8),
                 justify="left", anchor="w", wraplength=830).pack(fill="x", pady=(5, 0))

    # ------------------------------------------------------------ context tab
    def _build_context_tab(self):
        tab = tk.Frame(self.tab_holder, bg=BG)
        self.context_tab = tab
        tk.Label(tab, text="选择将哪些细节作为上下文发给 AI（可精确到每个字段）。",
                 bg=BG, fg=GOLD, font=(FONT_T, 11, "bold")).pack(anchor="w")
        tk.Label(tab, text="提示：并非越多越好。信息越多越占 Token；下面每个总开关和子项都可以单独调整，手动改后自动切换为“自定义”。",
                 bg=BG, fg=DIM, font=(FONT, 8), anchor="w").pack(anchor="w", pady=(1, 6))

        flags = self.cfg.get("context") or {}
        self.ctx_vars = {key: tk.BooleanVar(value=bool(flags.get(key, True)))
                         for key in CONTEXT_BOOL_KEYS}
        self.v_turns = tk.StringVar(value=str(flags.get("history_turns", 2)))
        self.v_turn_chars = tk.StringVar(value=str(flags.get("history_turn_chars", 180)))
        self.v_inv_max = tk.StringVar(value=str(flags.get("inventory_max_items", 99)))
        self.v_story_chars = tk.StringVar(value=str(flags.get("story_max_chars", 360)))
        self.ctx_num_vars = {
            "history_turns": self.v_turns,
            "history_turn_chars": self.v_turn_chars,
            "inventory_max_items": self.v_inv_max,
            "story_max_chars": self.v_story_chars,
        }

        tk.Label(tab, text="上下文预设", bg=BG, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(anchor="w", pady=(0, 3))
        presets = tk.Frame(tab, bg=BG)
        presets.pack(fill="x", pady=(0, 8))
        for i in range(4):
            presets.grid_columnconfigure(i, weight=1, uniform="preset")
        self.preset_btns = {}
        for i, name in enumerate(("精简", "标准", "全面", "自定义")):
            title, sub = CONTEXT_PRESET_HINTS[name]
            b = tk.Button(presets, text=f"{name}  ·  {title}\n{sub}",
                          command=lambda n=name: self._apply_context_preset(n),
                          bg=PANEL2, fg=TEXT, activebackground=PANEL3, activeforeground=GOLD,
                          relief="flat", bd=0, highlightthickness=1,
                          highlightbackground=LINE, cursor="hand2",
                          font=(FONT, 8), padx=8, pady=6, height=2)
            b.grid(row=0, column=i, sticky="ew", padx=(0, 4 if i < 3 else 0))
            self.preset_btns[name] = b

        opts = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        opts.pack(fill="both", expand=True)
        tk.Label(opts, text="上下文细项（修改后仍要保存）", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(anchor="w", padx=14, pady=(6, 2))
        grid = tk.Frame(opts, bg=PANEL)
        grid.pack(fill="both", expand=True, padx=14, pady=(0, 4))
        for col in range(4):
            grid.grid_columnconfigure(col, weight=1, uniform="ctxcol")

        self.ctx_checks = {}

        def group(col, title):
            gf = tk.Frame(grid, bg=PANEL)
            gf.grid(row=0, column=col, sticky="new", padx=(0, 10))
            tk.Label(gf, text=title, bg=PANEL, fg=GOLD_SOFT,
                     font=(FONT_T, 9, "bold")).pack(anchor="w", pady=(3, 3))
            return gf

        def check(parent, key, title, detail=""):
            rowf = tk.Frame(parent, bg=PANEL)
            rowf.pack(fill="x", anchor="w", pady=(1, 0))
            cb = tk.Checkbutton(rowf, text=" " + title, variable=self.ctx_vars[key],
                                command=self._context_user_changed,
                                bg=PANEL, fg=TEXT, selectcolor=PANEL2,
                                activebackground=PANEL, activeforeground=GOLD,
                                disabledforeground=DIM,
                                font=(FONT, 9), highlightthickness=0, bd=0,
                                anchor="w")
            cb.pack(anchor="w")
            self.ctx_checks[key] = cb
            if detail:
                tk.Label(parent, text=detail, bg=PANEL, fg=DIM, font=(FONT, 8),
                         anchor="w", justify="left", wraplength=250).pack(anchor="w", padx=(24, 0))

        def number_row(parent, title, var, lo, hi):
            rowf = tk.Frame(parent, bg=PANEL)
            rowf.pack(fill="x", anchor="w", pady=(4, 0))
            tk.Label(rowf, text=title, bg=PANEL, fg=MUTED, font=(FONT, 8)).pack(side="left")
            tk.Spinbox(rowf, from_=lo, to=hi, width=4, textvariable=var,
                       bg=PANEL2, fg=TEXT, buttonbackground=PANEL3, relief="flat",
                       font=(FONT, 8), insertbackground=GOLD).pack(side="left", padx=(4, 0))

        # A. 实时状态：原“实时状态”大开关拆成 5 组字段
        gf = group(0, "— A. 实时状态 —")
        check(gf, "include_state", "启用实时状态（总开关）")
        check(gf, "state_location", "位置、坐标、日期 / 回合", "地点、地图层、x/y、游戏日期、时间、回合")
        check(gf, "state_vitals", "生命 / 魔力 / 体力", "HP、MP、体力 SP 的当前值和上限")
        check(gf, "state_progress", "等级与经验", "等级 Lv、当前经验、距下一级还需多少经验")
        check(gf, "state_wealth", "金币 / 白金币 / 速度 / 负重", "四种状态数值和当前负重百分比")
        check(gf, "state_conditions", "异常状态", "例如中毒、睡眠及其强度；正常会写“无异常”")
        check(gf, "state_npcs", "附近人物（只读）", "当前地图存活人物的名字、身份、态度、距离与方向")
        check(gf, "state_shop", "当前商店货架（只读）", "仅打开买入界面时：商品名、数量、估算买价")
        tk.Label(gf, text="○ 角色属性、技能清单：尚未接入读取", bg=PANEL, fg=DIM,
                 font=(FONT, 8), anchor="w").pack(anchor="w", pady=(6, 0))

        # B. 行囊与装备
        gf = group(1, "— B. 行囊与装备 —")
        check(gf, "include_inventory", "启用行囊与装备（总开关）")
        check(gf, "inventory_equipment", "装备槽清单", "头、身体、武器、披风、手部、足部、射击、弹药等槽位")
        check(gf, "inventory_details", "品质 / 数值 / 重量细节", "品质、骰子、攻击、DV/PV、每格重量")
        check(gf, "inventory_bag", "背包物品清单", "每一格的物品名和数量（含已装备项）")
        number_row(gf, "最多发送物品", self.v_inv_max, 1, 99)
        tk.Label(gf, text="格（1–99；超过会注明共多少格）", bg=PANEL, fg=DIM,
                 font=(FONT, 8), anchor="w").pack(anchor="w")
        tk.Label(gf, text="未识别物品仍显示外观名，不会保证是真名。", bg=PANEL, fg=DIM,
                 font=(FONT, 8), anchor="w").pack(anchor="w", pady=(4, 0))

        # C. 剧情与本地原文
        gf = group(2, "— C. 剧情与原文 —")
        check(gf, "include_story", "当前剧情 / 对白（OCR）", "从游戏画面读到的当前页文字，最多发给模型的字数可调")
        number_row(gf, "剧情最多字数", self.v_story_chars, 80, 600)
        tk.Label(gf, text="字（80–600）", bg=PANEL, fg=DIM,
                 font=(FONT, 8), anchor="w").pack(anchor="w")
        check(gf, "story_ocr_notice", "附加 OCR 可能有误的提醒", "在剧情资料段加一句“可能有识别误差，请结合上下文理解”")
        check(gf, "include_lore", "城市历史 / 游戏原文", "与当前城市和问题相关的 talk.txt / book.txt 原文摘录")
        tk.Label(gf, text="游戏原文按问题检索；不是所有世界设定都有原文。", bg=PANEL, fg=DIM,
                 font=(FONT, 8), anchor="w", wraplength=250, justify="left").pack(anchor="w", pady=(4, 0))

        # D. 对话记忆
        gf = group(3, "— D. 对话记忆 —")
        check(gf, "include_history", "启用最近对话历史（总开关）")
        number_row(gf, "最近", self.v_turns, 0, 20)
        tk.Label(gf, text="轮（一问一答算 1 轮，0–20）", bg=PANEL, fg=DIM,
                 font=(FONT, 8), anchor="w").pack(anchor="w")
        number_row(gf, "每条最多", self.v_turn_chars, 80, 300)
        tk.Label(gf, text="字（80–300）", bg=PANEL, fg=DIM, font=(FONT, 8)).pack(anchor="w")
        check(gf, "history_include_assistant", "带上艾琳的上一轮回答", "不勾时只把最近 N 轮旅人提问带入历史")
        tk.Label(gf, text="历史消息不计入系统提示词；超过上下文上限时仍会自动裁掉最旧消息。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), anchor="w", wraplength=250, justify="left").pack(anchor="w", pady=(4, 0))

        # 勾选/改数字就会离开预设，自动显示为“自定义”。
        for num_var in self.ctx_num_vars.values():
            num_var.trace_add("write", lambda *_: self._context_user_changed())
        self._sync_context_controls()
        self._ctx_custom_mode = self._detect_context_preset() is None
        self._refresh_preset_buttons()
        info = tk.Frame(tab, bg=BG)
        info.pack(fill="x", pady=(4, 0))
        self.ctx_stats_label = tk.Label(info, text="", bg=BG, fg=TEAL,
                                        font=(FONT, 8), anchor="w", justify="left")
        self.ctx_stats_label.pack(side="left", fill="x", expand=True)
        _btn(info, "预览发送资料", self._preview_context).pack(side="right")
        _btn(info, "恢复标准预设", lambda: self._apply_context_preset("标准")).pack(side="right", padx=(0, 5))
        tk.Label(tab, text="这里只改变发给模型的上下文，不会改变艾琳读取内存/OCR 的方式，也不会写入游戏存档。",
                 bg=BG, fg=DIM, font=(FONT, 8), anchor="w").pack(fill="x", pady=(2, 0))
        self.after(150, self._refresh_context_summary)

    # ----------------------------------------------------------- dialogue tab
    def _build_dialogue_tab(self):
        tab = tk.Frame(self.tab_holder, bg=BG)
        self.dialogue_tab = tab
        tk.Label(tab, text="自定义对话 · 给艾琳的补充要求", bg=BG, fg=GOLD,
                 font=(FONT_T, 11, "bold")).pack(anchor="w")
        tk.Label(tab,
                 text=("在这里写下你希望艾琳遵守的说话偏好（可选）。它会追加在系统提示词后面，\n"
                       "但不会覆盖“游戏里的事实”、资料开关和只读边界。留空就不添加。"),
                 bg=BG, fg=DIM, font=(FONT, 9), justify="left").pack(anchor="w", pady=(2, 8))
        tk.Label(tab, text="示例：回答尽量短一点，先给结论，再给一句提醒；看不懂的地方直接说不知道，不要编。",
                 bg=BG, fg=MUTED, font=(FONT, 8)).pack(anchor="w", pady=(0, 4))

        # 随游戏启动：只管“游戏启动后是否自动开军师”，不是 Windows 开机自启开关。
        gs = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        gs.pack(fill="x", pady=(2, 8))
        gsrow = tk.Frame(gs, bg=PANEL)
        gsrow.pack(fill="x", padx=12, pady=(6, 1))
        tk.Label(gsrow, text="随游戏启动", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        self.v_auto_game = tk.BooleanVar(value=ai_config.auto_open_with_game(self.cfg))
        self.chk_auto_game = tk.Checkbutton(
            gsrow, text=" 游戏启动后自动打开军师", variable=self.v_auto_game,
            bg=PANEL, fg=TEXT, selectcolor=PANEL2,
            activebackground=PANEL, activeforeground=GOLD,
            font=(FONT, 9), highlightthickness=0, bd=0, anchor="w")
        self.chk_auto_game.pack(side="left", padx=(14, 0))
        tk.Label(gs,
                 text=("勾选后，看到 ElonaPlus 2.30 启动就会自动打开军师窗口，已经在运行则不会重复打开；"
                       "取消后不再自动打开，仍可手动启动。保存后立即生效。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w",
                 wraplength=650).pack(fill="x", padx=12, pady=(0, 6))

        # 开屏动画：启动时先播一小段开屏再亮主窗（关掉就直接亮主窗）。
        spcard = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        spcard.pack(fill="x", pady=(0, 8))
        sprow = tk.Frame(spcard, bg=PANEL)
        sprow.pack(fill="x", padx=12, pady=(6, 1))
        tk.Label(sprow, text="开屏动画", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        self.v_splash = tk.BooleanVar(
            value=ai_config.splash_settings(self.cfg)["enabled"])
        self.chk_splash = tk.Checkbutton(
            sprow, text=" 启动时播放艾琳开屏", variable=self.v_splash,
            bg=PANEL, fg=TEXT, selectcolor=PANEL2,
            activebackground=PANEL, activeforeground=GOLD,
            font=(FONT, 9), highlightthickness=0, bd=0, anchor="w")
        self.chk_splash.pack(side="left", padx=(14, 0))
        tk.Label(spcard,
                 text=("开屏先于主页出现，把整个军师窗口盖严：四角金框、像素艾琳和一条灯笼槽，\n"
                       "灯笼一格格亮满再淡出，主页这时候才放出来。在开屏上点一下可以跳过；关掉后启动直接亮主窗。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w",
                 wraplength=650).pack(fill="x", padx=12, pady=(0, 6))

        # 地图跳转：管的是对话里 AI 的 MAP 标记能不能自动弹地图；顶栏手动「地图」按钮不受影响。
        mapcard = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        mapcard.pack(fill="x", pady=(0, 8))
        mrow = tk.Frame(mapcard, bg=PANEL)
        mrow.pack(fill="x", padx=12, pady=(6, 1))
        tk.Label(mrow, text="地图跳转", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        self.v_map_jump = tk.BooleanVar(value=ai_config.map_jump_enabled(self.cfg))
        self.chk_map_jump = tk.Checkbutton(
            mrow, text=" 旅人问路时允许艾琳自动打开地图", variable=self.v_map_jump,
            bg=PANEL, fg=TEXT, selectcolor=PANEL2,
            activebackground=PANEL, activeforeground=GOLD,
            font=(FONT, 9), highlightthickness=0, bd=0, anchor="w")
        self.chk_map_jump.pack(side="left", padx=(14, 0))
        tk.Label(mapcard,
                 text=("只在本轮明确问路或叫你看地图时自动弹出；闲聊提到地名不弹。"
                       "关闭后顶栏「地图」仍可手动打开，保存后立即生效。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w",
                 wraplength=650).pack(fill="x", padx=12, pady=(0, 6))

        # 主动搭话：本地陪伴节奏，不是提示词内容。
        comp = ai_config.proactive_settings(self.cfg)
        self.v_proactive = tk.BooleanVar(value=comp["proactive_enabled"])
        self.v_proactive_turns = tk.StringVar(value=str(comp["proactive_turns"]))
        companion = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        companion.pack(fill="x", pady=(2, 8))
        crow = tk.Frame(companion, bg=PANEL)
        crow.pack(fill="x", padx=12, pady=(6, 1))
        tk.Label(crow, text="主动搭话", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        tk.Checkbutton(crow, text=" 旅人沉默时让艾琳先开口", variable=self.v_proactive,
                       bg=PANEL, fg=TEXT, selectcolor=PANEL2,
                       activebackground=PANEL, activeforeground=GOLD,
                       font=(FONT, 9), highlightthickness=0, bd=0,
                       anchor="w").pack(side="left", padx=(14, 0))
        tk.Label(crow, text="满", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(14, 0))
        tk.Spinbox(crow, from_=5, to=999, width=4, textvariable=self.v_proactive_turns,
                   bg=PANEL2, fg=TEXT, buttonbackground=PANEL3, relief="flat",
                   font=(FONT, 9), insertbackground=GOLD).pack(side="left", padx=(5, 4))
        tk.Label(crow, text="个游戏回合后，由艾琳先找个话头。", bg=PANEL, fg=TEXT,
                 font=(FONT, 9)).pack(side="left")
        tk.Label(companion,
                 text=("默认 30 回合，按游戏回合计时（暂停、挂机不计时）。她主动开口而你没接时，"
                       "等待会按 2 倍、4 倍逐步拉长；你一回复就重新计时。\n"
                       "每次主动搭话都是一次普通模型请求（只发文字、不自动截图）；她也可以选择不开口。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w").pack(
                     fill="x", padx=12, pady=(0, 6))

        # Live2D 桌宠总开关与表情区的小开关共用配置；首次配对自动完成。
        l2d = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        l2d.pack(fill="x", pady=(0, 8))
        lrow = tk.Frame(l2d, bg=PANEL)
        lrow.pack(fill="x", padx=12, pady=(6, 2))
        tk.Label(lrow, text="Live2D 桌宠", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(side="left")
        self.v_l2d_enabled = tk.BooleanVar(value=bool(self.l2d_cfg.get("enabled")))
        tk.Checkbutton(lrow, text=" 启用桌宠（自动启动并连接）", variable=self.v_l2d_enabled,
                       bg=PANEL, fg=TEXT, selectcolor=PANEL2,
                       activebackground=PANEL, activeforeground=GOLD,
                       font=(FONT, 9), highlightthickness=0, bd=0,
                       anchor="w").pack(side="left", padx=(14, 0))
        tk.Label(lrow, text="首次自动配对 · 只连接本机",
                 bg=PANEL, fg=DIM, font=(FONT, 8)).pack(side="left", padx=(12, 0))
        interaction = ai_config.interaction_settings(self.cfg)
        self.v_interaction_chars = tk.StringVar(value=str(interaction.get("max_chars", 30)))
        irow = tk.Frame(l2d, bg=PANEL)
        irow.pack(fill="x", padx=12, pady=(0, 2))
        tk.Label(irow, text="触碰回应", bg=PANEL, fg=MUTED,
                 font=(FONT, 9)).pack(side="left")
        tk.Label(irow, text="被点击或抚摸时最多说", bg=PANEL, fg=TEXT,
                 font=(FONT, 9)).pack(side="left", padx=(5, 0))
        tk.Spinbox(irow, from_=10, to=120, width=4, textvariable=self.v_interaction_chars,
                   bg=PANEL2, fg=TEXT, buttonbackground=PANEL3, relief="flat",
                   font=(FONT, 9), insertbackground=GOLD).pack(side="left", padx=(5, 4))
        tk.Label(irow, text="字（默认 30）。只管点击、抚摸、拖动的回应，不受主动搭话开关影响。",
                 bg=PANEL, fg=DIM, font=(FONT, 8)).pack(side="left")
        erow = tk.Frame(l2d, bg=PANEL)
        erow.pack(fill="x", padx=12, pady=(2, 2))
        tk.Label(erow, text="本机地址", bg=PANEL, fg=MUTED,
                 font=(FONT, 9)).pack(side="left")
        self.v_l2d_url = tk.StringVar(value=str(self.l2d_cfg.get("base_url") or ""))
        tk.Entry(erow, textvariable=self.v_l2d_url, width=27, bg=PANEL2, fg=TEXT,
                 relief="flat", insertbackground=GOLD, font=(FONT, 9)).pack(
                     side="left", padx=(5, 12))
        tk.Label(erow, text="Token", bg=PANEL, fg=MUTED,
                 font=(FONT, 9)).pack(side="left")
        self.v_l2d_token = tk.StringVar(value=str(self.l2d_cfg.get("token") or ""))
        self.v_l2d_show = tk.BooleanVar(value=False)
        self.l2d_token_entry = tk.Entry(
            erow, textvariable=self.v_l2d_token, width=24, show="•", bg=PANEL2, fg=TEXT,
            relief="flat", insertbackground=GOLD, font=(FONT, 9))
        self.l2d_token_entry.pack(side="left", padx=(5, 6))
        tk.Checkbutton(erow, text="显示", variable=self.v_l2d_show,
                       command=self._toggle_l2d_token, bg=PANEL, fg=MUTED,
                       selectcolor=PANEL2, activebackground=PANEL,
                       activeforeground=GOLD, font=(FONT, 8),
                       highlightthickness=0, bd=0).pack(side="left")
        skinrow = tk.Frame(l2d, bg=PANEL)
        self.skin_row = skinrow
        tk.Label(skinrow, text="模型", bg=PANEL, fg=MUTED,
                 font=(FONT, 9)).pack(side="left")
        self.v_l2d_skin = tk.StringVar(value="")
        self._l2d_skin_ids = {}
        self.l2d_skin_combo = ttk.Combobox(
            skinrow, textvariable=self.v_l2d_skin, width=24, values=[],
            state="disabled", style="Dark.TCombobox", font=(FONT, 9))
        self.l2d_skin_combo.pack(side="left", padx=(5, 6))
        self.l2d_skin_refresh_btn = _btn(skinrow, "刷新模型", self._refresh_skin_models)
        self.l2d_skin_refresh_btn.pack(side="left")
        self.l2d_skin_note = tk.Label(
            skinrow, text="桌宠连接后会自动读取模型。", bg=PANEL, fg=DIM,
            font=(FONT, 8), anchor="w", justify="left")
        self.l2d_skin_note.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self._l2d_hint_label = tk.Label(l2d,
                 text=("这里的开关和表情区右上角的小开关同步。打开会自动启动桌宠并配对一次，下次启动军师自动连接；关闭会退出桌宠。\n"
                       "默认 http://127.0.0.1:37650 。地址和 Token 通常留空即可，仅手动管理桌宠时填写。\n"
                       "Token 只保存在本机 配置\\live2d_link.json，不会写进日志或聊天。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w")
        self._l2d_hint_label.pack(
                     fill="x", padx=12, pady=(0, 6))
        box = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        box.pack(fill="both", expand=True)
        self.dialogue_text = tk.Text(box, wrap="word", bg=PANEL, fg=TEXT, relief="flat",
                                     bd=0, font=(FONT, 10), padx=12, pady=10,
                                     insertbackground=GOLD, insertwidth=2,
                                     selectbackground="#2e4a70")
        dscroll = tk.Scrollbar(box, orient="vertical", command=self.dialogue_text.yview)
        self.dialogue_text.configure(yscrollcommand=dscroll.set)
        dscroll.pack(side="right", fill="y")
        self.dialogue_text.pack(side="left", fill="both", expand=True)
        row = tk.Frame(tab, bg=BG)
        row.pack(fill="x", pady=(6, 0))
        _btn(row, "清空补充要求", self._clear_dialogue).pack(side="left")
        tk.Label(row, text="  只保存在本机配置（配置\\advisor_config.json），不会自动发给云端之外的任何地方。",
                 bg=BG, fg=DIM, font=(FONT, 8)).pack(side="left", padx=(8, 0))

    # -------------------------------------------------------------- voice tab
    def _build_voice_tab(self):
        tab = tk.Frame(self.tab_holder, bg=BG)
        self.voice_tab = tab
        lang = ai_config.language_settings(self.cfg)
        voice = ai_config.voice_settings(self.cfg)
        self.v_lang = tk.StringVar(value=lang.get("reply_language", "zh"))
        self.v_lang_zh = tk.BooleanVar(value=bool(lang.get("show_translation", True)))
        self.v_bubble_enabled = tk.BooleanVar(value=bool(voice.get("bubble_enabled", True)))
        self.v_voice_enabled = tk.BooleanVar(value=bool(voice.get("enabled")))
        self.v_voice_speed = tk.StringVar(value=str(voice.get("speed", 0.95)))
        self.v_voice_output = tk.StringVar(value=str(voice.get("output") or "speakers"))

        tk.Label(tab, text="语言与语音 · 文字聊天，桌宠说日语", bg=BG, fg=GOLD,
                 font=(FONT_T, 11, "bold")).pack(anchor="w")
        tk.Label(tab,
                 text=("聊天框始终显示简体中文；日语语音只作为一份不显示的朗读稿交给桌宠。\n"
                       "只改这台电脑的显示与朗读；角色设定、记忆内容和游戏数据都不改。"),
                 bg=BG, fg=DIM, font=(FONT, 9), justify="left").pack(anchor="w", pady=(2, 8))

        language = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        language.pack(fill="x", pady=(0, 8))
        tk.Label(language, text="对话文字与桌宠朗读", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(anchor="w", padx=12, pady=(8, 2))
        tk.Radiobutton(language, text="简体中文文字（不启用日语朗读）", value="zh",
                       variable=self.v_lang, bg=PANEL, fg=TEXT, selectcolor=PANEL2,
                       activebackground=PANEL, activeforeground=GOLD, highlightthickness=0,
                       font=(FONT, 10), anchor="w",
                       command=self._voice_lang_changed).pack(anchor="w", padx=14, pady=(1, 0))
        tk.Label(language,
                 text="保持现有中文对话和中文设定；这个模式不生成日语朗读稿，所以日语语音不生效。\n桌宠气泡仍可单独使用。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left").pack(anchor="w", padx=35)
        tk.Radiobutton(language,
                       text="中文文字 + 日语语音（聊天框只显示中文，桌宠朗读日语）", value="ja",
                       variable=self.v_lang, bg=PANEL, fg=TEXT, selectcolor=PANEL2,
                       activebackground=PANEL, activeforeground=GOLD, highlightthickness=0,
                       font=(FONT, 10), anchor="w",
                       command=self._voice_lang_changed).pack(anchor="w", padx=14, pady=(6, 0))
        tk.Label(language,
                 text=("聊天框依然显示完整的中文回复；模型另写一份不显示的日语朗读稿（[[JA]] 之后），\n"
                       "只交给桌宠朗读。日语原文不会出现在聊天区；记忆仍按中文内容保存。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left").pack(anchor="w", padx=35)
        tk.Label(language,
                 text="说明：「[[JA]]」及后面的日语朗读稿只在后台使用，不会显示在聊天记录里。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left").pack(anchor="w", padx=35, pady=(4, 6))

        speech = tk.Frame(tab, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        speech.pack(fill="x", pady=(0, 8))
        tk.Label(speech, text="桌宠气泡与日语语音（各自独立）", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 10, "bold")).pack(anchor="w", padx=12, pady=(8, 2))
        self.v_bubble_enabled_check = tk.Checkbutton(
            speech, text="显示桌宠气泡（在桌宠头顶显示这条回复的中文；不需要同时开日语语音）",
            variable=self.v_bubble_enabled, bg=PANEL, fg=TEXT, selectcolor=PANEL2,
            activebackground=PANEL, activeforeground=GOLD, highlightthickness=0,
            font=(FONT, 10), anchor="w")
        self.v_bubble_enabled_check.pack(anchor="w", padx=14, pady=(0, 2))
        tk.Label(speech, text="关闭就只留聊天框文字；表情和动作仍然跟着回复走。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w").pack(
                     fill="x", padx=35, pady=(0, 6))
        self.v_voice_enabled_check = tk.Checkbutton(
            speech, text="日语朗读（用 DeepFish 声线 · 本机显卡合成；关闭只影响声音，不影响气泡）",
            variable=self.v_voice_enabled, bg=PANEL, fg=TEXT, selectcolor=PANEL2,
            activebackground=PANEL, activeforeground=GOLD, highlightthickness=0,
            font=(FONT, 10), anchor="w")
        self.v_voice_enabled_check.pack(anchor="w", padx=14, pady=(0, 2))
        srow = tk.Frame(speech, bg=PANEL)
        srow.pack(fill="x", padx=35, pady=(2, 0))
        tk.Label(srow, text="语速", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.v_voice_speed_spin = tk.Spinbox(
            srow, from_=0.70, to=1.30, increment=0.01, width=5,
            textvariable=self.v_voice_speed, bg=PANEL2, fg=TEXT,
            buttonbackground=PANEL3, relief="flat", font=(FONT, 9),
            insertbackground=GOLD)
        self.v_voice_speed_spin.pack(side="left", padx=(6, 8))
        tk.Label(srow, text="0.70～1.30 · 已试听推荐的默认 0.95（改后点保存才生效）",
                 bg=PANEL, fg=DIM, font=(FONT, 8)).pack(side="left")
        orow = tk.Frame(speech, bg=PANEL)
        orow.pack(fill="x", padx=35, pady=(6, 0))
        tk.Label(orow, text="播放到", bg=PANEL, fg=MUTED, font=(FONT, 9)).pack(side="left")
        self.v_voice_output_radios = []
        for value, label in (("speakers", "电脑音响（默认）"), ("bluetooth", "蓝牙耳机")):
            rb = tk.Radiobutton(
                orow, text=label, value=value, variable=self.v_voice_output,
                bg=PANEL, fg=TEXT, selectcolor=PANEL2, activebackground=PANEL,
                activeforeground=GOLD, highlightthickness=0, font=(FONT, 9),
                anchor="w")
            rb.pack(side="left", padx=(10, 0))
            self.v_voice_output_radios.append(rb)
        tk.Label(speech,
                 text="默认用电脑音响；选蓝牙耳机但耳机没连上/打不开时，会自动改用电脑音响并在底部提示。",
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w").pack(
                     fill="x", padx=12, pady=(4, 0))
        tk.Label(speech,
                 text=("只念隐藏的日语朗读稿：聊天区的中文文字、花括号动作、Live2D 标记都不朗读。\n"
                       "首句要先加载本地声线，往往要等十几秒；之后每句还要合成，不是秒回，也不影响文字先显示。\n"
                       "语音只在本机用显卡合成，不把文字或声音再发给别的服务。"),
                 bg=PANEL, fg=DIM, font=(FONT, 8), justify="left", anchor="w").pack(
                     fill="x", padx=12, pady=(4, 8))
        self._voice_lang_changed()

    def _voice_lang_changed(self):
        """语言为中文时灰掉语音开关，避免以为能中文朗读。"""
        try:
            state = "normal" if self.v_lang.get() == "ja" else "disabled"
            self.v_voice_enabled_check.configure(state=state)
            self.v_voice_speed_spin.configure(state=state)
            for rb in getattr(self, "v_voice_output_radios", []):
                rb.configure(state=state)
        except (tk.TclError, AttributeError):
            pass

    def _toggle_l2d_token(self):
        """token 输入默认遮挡；切到显示时也不写入日志或任何提示。"""
        try:
            self.l2d_token_entry.configure(show="" if self.v_l2d_show.get() else "•")
        except tk.TclError:
            pass

    def _refresh_skin_models(self):
        """手动重读 /v1/models；不阻塞设置界面，结果由 _poll 刷新。"""
        mgr = getattr(self.app, "l2d_skins", None)
        if mgr is None:
            return
        try:
            mgr.refresh_models()
        except Exception:
            pass
        self._refresh_skin_controls()

    def _refresh_skin_controls(self):
        """根据桌宠真实回执更新模型下拉框；旧后端/未支持时整行不显示。"""
        if not hasattr(self, "l2d_skin_combo"):
            return
        mgr = getattr(self.app, "l2d_skins", None)
        snap = None
        if mgr is not None:
            try:
                snap = mgr.snapshot()
            except Exception:
                snap = None
        if not snap or snap.get("supported") is False:
            try:
                self.save_btn.configure(state="normal")
            except (tk.TclError, AttributeError):
                pass
            try:
                if self.skin_row.winfo_manager():
                    self.skin_row.pack_forget()
            except tk.TclError:
                pass
            return
        try:
            if not self.skin_row.winfo_manager():
                self.skin_row.pack(fill="x", padx=12, pady=(4, 2),
                                   before=self._l2d_hint_label)
        except tk.TclError:
            return

        models = snap.get("models") or []
        ids = {}
        names = []
        for item in models:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            ident = str(item.get("id") or "")
            if name and ident and name not in ids:
                ids[name] = ident
                names.append(name)
        self._l2d_skin_ids = ids
        old = self.v_l2d_skin.get()
        phase = snap.get("phase") or "offline"
        target_id = (snap.get("pending") or snap.get("queued")
                     or snap.get("current") or "")
        pick = next((n for n, i in ids.items() if i == target_id), "")
        # 空闲时显示后端的真实 current；切换失败时也要退回实际当前皮肤，
        # 不能把用户刚才选中的失败项继续留在下拉框里。
        if old not in names or (phase == "ready" and snap.get("error_message")):
            self.v_l2d_skin.set(pick)
        self.l2d_skin_combo.configure(values=names)

        busy = bool(snap.get("busy")) or phase in ("loading", "switching")
        self.l2d_skin_combo.configure(
            state=("readonly" if phase == "ready" else "disabled"))
        self.l2d_skin_refresh_btn.configure(
            state=("normal" if snap.get("connected") and not busy else "disabled"))
        try:
            self.save_btn.configure(state=("disabled" if busy else "normal"))
        except (tk.TclError, AttributeError):
            pass
        current = str(snap.get("current") or "")
        current_name = next((n for n, i in ids.items() if i == current), current)
        msg = str(snap.get("error_message") or "")
        fg = DIM
        if phase == "ready":
            if msg:
                note, fg = msg, ROSE
            elif names:
                note = f"共 {len(names)} 个模型；当前：{current_name or '未知'}。保存设置后切换。"
            else:
                note, fg = "暂时没有可用模型，可点「刷新模型」重试。", ROSE
        elif phase == "loading":
            if msg:
                note, fg = msg + " 正在核对当前皮肤…", ROSE
            else:
                note, fg = "正在读取桌宠的皮肤列表…", GOLD_SOFT
        elif phase == "switching":
            note, fg = "正在切换模型，请稍候…", GOLD_SOFT
        elif phase == "error":
            note, fg = "读取模型列表失败：" + (msg or "请点「刷新模型」重试。"), ROSE
        elif phase == "offline":
            note = "桌宠连接后会自动读取模型。"
        elif phase == "disabled":
            note = "启用桌宠后可以读取并选择模型。"
        else:
            note = ""
        try:
            self.l2d_skin_note.configure(text=note, fg=fg)
        except tk.TclError:
            pass

    # --------------------------------------------------------------- data fill
    def _queue_line(self, i):
        p = self.providers[i]
        name = p.get("name") or p.get("id") or "未命名 API"
        model = p.get("model") or "未填模型"
        miss = ai_backend.config_problem(p)
        status = "✓ 已配置" if not miss else "✗ " + miss + "（跳过）"
        return f"  {i + 1}. {name}   ·   {p.get('kind', 'openai')}   ·   {model}      {status}"

    def _refresh_queue_list(self):
        if not hasattr(self, "queue_list"):
            return
        self._queue_syncing = True
        try:
            self.queue_list.delete(0, "end")
            for i, p in enumerate(self.providers):
                self.queue_list.insert("end", self._queue_line(i))
            if self.providers:
                self.queue_list.selection_clear(0, "end")
                self.queue_list.selection_set(self.selected_idx)
                self.queue_list.see(self.selected_idx)
        finally:
            self._queue_syncing = False

    def _provider_preset_name(self, provider):
        """按当前地址反查供应商预设；手改过地址或自定义网关会显示「自定义」。"""
        kind = str(provider.get("kind") or "openai")
        url = str(provider.get("base_url") or "").strip().rstrip("/").lower()
        for key, preset in PROVIDER_PRESETS.items():
            if (preset.get("base_url") and preset.get("kind") == kind
                    and url == preset["base_url"].rstrip("/").lower()):
                return key
        return "自定义"

    def _provider_preset_chosen(self, _event=None):
        """供应商下拉：只改这一条的入口配置，不动队列顺序和已经填好的数值参数。"""
        key = self.v_preset.get()
        preset = PROVIDER_PRESETS.get(key)
        if preset is None:
            return
        old_url = self.v_url.get().strip().rstrip("/").lower()
        new_url = preset["base_url"].strip().rstrip("/").lower()
        self.v_name.set(preset["name"])
        self.v_kind.set(preset["kind"])
        self.v_url.set(preset["base_url"])
        self.v_model.set(preset["model"])
        self.v_vision.set(bool(preset.get("supports_vision", False)))
        # 换到另一家供应商时必须清掉旧 Key，避免把上一家的密钥发给新地址。
        if old_url != new_url:
            self.v_key.set("")
        self.v_show_key.set(False)
        self.key_entry.configure(show="•")
        if key == "自定义":
            self.save_note.configure(
                text="已切换为自定义：请填写 API 地址（Base URL）和模型名，再填 API Key。",
                fg=GOLD_SOFT)
        else:
            self.save_note.configure(
                text=f"「{key}」已填入常用地址和模型名；请补全自己的 API Key。"
                     "模型名或地址如有更新，可直接在下方修改；可用性以服务商账户为准。",
                fg=GOLD_SOFT)

    def _load_provider(self):
        p = self.providers[self.selected_idx]
        self.v_preset.set(self._provider_preset_name(p))
        self.v_name.set(str(p.get("name") or ""))
        self.v_kind.set(str(p.get("kind") or "openai"))
        self.v_url.set(str(p.get("base_url") or ""))
        self.v_model.set(str(p.get("model") or ""))
        self.v_vision.set(ai_config.provider_supports_vision(p))
        self.v_key.set(str(p.get("api_key") or ""))
        self.v_temp.set(str(p.get("temperature", 0.65)))
        self.v_max.set(str(p.get("max_tokens", 300)))
        self.v_timeout.set(str(p.get("timeout", 180 if p.get("kind") == "ollama" else 120)))
        self.v_ctx.set(str(p.get("num_ctx", 2048)))
        self.v_show_key.set(False)
        self.key_entry.configure(show="•")

    def _form_provider(self):
        p = copy.deepcopy(self.providers[self.selected_idx])
        p.update({
            "name": self.v_name.get().strip(),
            "kind": self.v_kind.get().strip() or "openai",
            "base_url": self.v_url.get().strip(),
            "model": self.v_model.get().strip(),
            "api_key": self.v_key.get().strip(),
            "temperature": self.v_temp.get().strip(),
            "max_tokens": self.v_max.get().strip(),
            "timeout": self.v_timeout.get().strip(),
            "num_ctx": self.v_ctx.get().strip(),
            "supports_vision": bool(self.v_vision.get()),
        })
        return p

    def _store_current(self):
        if self.providers:
            self.providers[self.selected_idx] = self._form_provider()
        self._refresh_queue_list()

    def _queue_picked(self, _event=None):
        if getattr(self, "_queue_syncing", False):
            return
        sel = self.queue_list.curselection()
        if not sel:
            return
        idx = int(sel[0])
        if idx == self.selected_idx:
            return
        self._store_current()
        self.selected_idx = idx
        self._refresh_queue_list()
        self._load_provider()
        self.test_note.configure(text="只会测试当前选中的 API，不会发送游戏状态。", fg=DIM)

    def _select_connection(self, provider_id):
        """顶部连接类型卡片：选中已有条目；被删掉时按默认模板补回来。"""
        self._store_current()
        for i, p in enumerate(self.providers):
            if p.get("id") == provider_id:
                self.selected_idx = i
                self._refresh_queue_list()
                self._load_provider()
                self.test_note.configure(text="已选中该连接，可在下方编辑参数。", fg=GOLD_SOFT)
                return
        template = None
        for p in ai_config.default_providers():
            if p.get("id") == provider_id:
                template = copy.deepcopy(p)
                break
        if template is None:
            self._add_provider()
            return
        used = {p.get("id") for p in self.providers}
        new_id = provider_id
        n = 2
        while new_id in used:
            new_id = f"{provider_id}_{n}"
            n += 1
        template["id"] = new_id
        self.providers.append(template)
        self.selected_idx = len(self.providers) - 1
        self._refresh_queue_list()
        self._load_provider()
        self.test_note.configure(text="已添加一个新的连接模板，请补全地址、模型和 Key。", fg=GOLD_SOFT)

    def _move_selected(self, delta):
        i = self.selected_idx
        j = i + delta
        if j < 0 or j >= len(self.providers):
            self.test_note.configure(text="已经在队列的边缘了。", fg=GOLD_SOFT)
            return
        self._store_current()
        self.providers[i], self.providers[j] = self.providers[j], self.providers[i]
        self.selected_idx = j
        self._refresh_queue_list()
        self._load_provider()
        self.test_note.configure(text=f"已移到第 {j + 1} 位；点「保存设置」后生效。", fg=GOLD_SOFT)

    def _add_provider(self):
        self._store_current()
        used = {p.get("id") for p in self.providers}
        n = 1
        while f"api_{n}" in used:
            n += 1
        self.providers.append({
            "id": f"api_{n}", "name": f"新 API {n}", "kind": "openai",
            "base_url": "", "model": "", "api_key": "",
            "temperature": 0.65, "max_tokens": 500, "timeout": 120, "num_ctx": 0,
        })
        self.selected_idx = len(self.providers) - 1
        self._refresh_queue_list()
        self._load_provider()
        self.test_note.configure(text="已在队尾添加一条 API，请在下方填地址、模型和 Key。", fg=GOLD_SOFT)

    def _delete_provider(self):
        if len(self.providers) <= 1:
            self.test_note.configure(text="队列里至少保留一条 API。", fg=GOLD_SOFT)
            return
        self._store_current()
        removed = self.providers.pop(self.selected_idx)
        self.selected_idx = min(self.selected_idx, len(self.providers) - 1)
        self._refresh_queue_list()
        self._load_provider()
        self.test_note.configure(
            text=f"已从队列移除「{removed.get('name') or removed.get('id')}」；点「保存设置」后生效。",
            fg=GOLD_SOFT)

    def _load_prompt_form(self):
        self.prompt_text.configure(state="normal")
        self.prompt_text.delete("1.0", "end")
        self.prompt_text.insert("1.0", self.cfg.get("prompt_template") or ai_config.DEFAULT_PROMPT)
        persona = self.cfg.get("personality_prompt")
        if not isinstance(persona, str):
            persona = ai_config.DEFAULT_PERSONALITY_PROMPT
        self.personality_text.delete("1.0", "end")
        self.personality_text.insert("1.0", persona)

    def _load_dialogue_form(self):
        self.dialogue_text.delete("1.0", "end")
        self.dialogue_text.insert("1.0", str(self.cfg.get("custom_dialogue") or ""))

    # ------------------------------------------------------------- context fill
    def _sync_context_controls(self):
        """总开关关掉时把从属的子项变灰，避免看起来像仍会发送。"""
        checks = getattr(self, "ctx_checks", {})
        for key, master in CONTEXT_CHILDREN.items():
            widget = checks.get(key)
            if widget is not None:
                widget.configure(state="normal" if bool(self.ctx_vars[master].get()) else "disabled")

    def _context_signature(self):
        sig = [bool(self.ctx_vars[k].get()) for k in CONTEXT_BOOL_KEYS]
        for key in CONTEXT_NUM_KEYS:
            try:
                sig.append(int(float(self.ctx_num_vars[key].get())))
            except Exception:
                sig.append(-999)
        return tuple(sig)

    def _detect_context_preset(self):
        current = self._context_signature()
        for name in ("精简", "标准", "全面"):
            p = CONTEXT_PRESETS[name]
            sig = tuple(bool(p.get(k, True)) for k in CONTEXT_BOOL_KEYS)
            sig += tuple(int(p[k]) for k in CONTEXT_NUM_KEYS)
            if sig == current:
                return name
        return None

    def _active_context_preset(self):
        if self._ctx_custom_mode:
            return "自定义"
        return self._detect_context_preset() or "自定义"

    def _refresh_preset_buttons(self):
        if not hasattr(self, "preset_btns"):
            return
        active = self._active_context_preset()
        for name, b in self.preset_btns.items():
            on = name == active
            b.configure(bg=PANEL3 if on else PANEL2, fg=GOLD if on else TEXT,
                        highlightbackground=GOLD_SOFT if on else LINE)

    def _context_user_changed(self):
        if getattr(self, "_ctx_programmatic", False):
            return
        self._ctx_custom_mode = False
        self._sync_context_controls()
        self._refresh_preset_buttons()
        self._refresh_context_summary()

    def _apply_context_preset(self, name):
        if name == "自定义":
            self._ctx_custom_mode = True
            self._refresh_preset_buttons()
            self._refresh_context_summary()
            self.save_note.configure(text="自定义：直接勾选下方开关（点保存生效）。", fg=GOLD_SOFT)
            return
        self._ctx_programmatic = True
        try:
            p = CONTEXT_PRESETS[name]
            for key in CONTEXT_BOOL_KEYS:
                self.ctx_vars[key].set(bool(p.get(key, True)))
            for key in CONTEXT_NUM_KEYS:
                self.ctx_num_vars[key].set(str(p[key]))
        finally:
            self._ctx_programmatic = False
        self._ctx_custom_mode = False
        self._sync_context_controls()
        self._refresh_preset_buttons()
        self._refresh_context_summary()
        self.save_note.configure(text=f"已套用上下文预设「{name}」；点「保存设置」后生效。", fg=GOLD_SOFT)

    def _collect_context(self):
        ctx = {key: bool(self.ctx_vars[key].get()) for key in CONTEXT_BOOL_KEYS}
        limits = {
            "history_turns": (0, 20),
            "history_turn_chars": (80, 300),
            "inventory_max_items": (1, 99),
            "story_max_chars": (80, 600),
        }
        for key, (lo, hi) in limits.items():
            try:
                val = int(float(self.ctx_num_vars[key].get()))
            except Exception:
                val = int(_STANDARD_CTX[key])
            ctx[key] = max(lo, min(hi, val))
        return ctx

    def _context_preview_messages(self):
        """组装预览消息。只在内存里组装字符串，不发送请求、不写配置。"""
        import engine
        cfg = copy.deepcopy(self.cfg)
        cfg["context"] = self._collect_context()
        try:
            cfg["prompt_template"] = self.prompt_text.get("1.0", "end-1c")
            cfg["personality_prompt"] = self.personality_text.get("1.0", "end-1c")
            cfg["custom_dialogue"] = self.dialogue_text.get("1.0", "end-1c").strip()
        except Exception:
            pass
        state = getattr(self.app, "state", None)
        story = getattr(self.app, "story", "") or ""
        hist = getattr(self.app, "history", []) or []
        question = getattr(self.app, "_last_question", "") or "（预览用的问题：这座城有什么历史？）"
        memory_text = ""
        try:
            mc = memory_agent.settings(cfg)
            store = getattr(self.app, "memory_store", None)
            if mc.get("enabled") and store is not None:
                import memory_semantic
                retrieval = memory_agent.retrieval_policy(cfg)
                recalled, _sem = memory_semantic.recall(
                    store, question, state, limit=int(mc.get("max_inject", 5)),
                    max_chars=int(mc.get("max_chars", 1000)), update_hits=False,
                    mention_ok=False, persist=False, enabled=bool(retrieval.get("use_semantic")),
                    embed_model=str(mc.get("embed_model") or "bge-m3:latest"),
                    min_sim=float(mc.get("semantic_min_sim", 0.46)),
                    timeout=float(mc.get("semantic_timeout", 45.0)))
                memory_text = store.format_for_prompt(recalled)
        except Exception:
            memory_text = ""
        stats = {}
        msgs = engine.build_messages(state, story, question, history=hist,
                                      config=cfg, stats=stats, memory_text=memory_text)
        return cfg, msgs, stats, state

    def _refresh_context_summary(self):
        if not hasattr(self, "ctx_stats_label"):
            return
        try:
            _cfg, msgs, stats, state = self._context_preview_messages()
            prefix = "未接入游戏（按空状态估算） · " if not state else ""
            text = (f"{prefix}当前预计发送 {stats['total_chars']} 字 / {stats['messages']} 条消息"
                    f"（约 {round(stats['total_chars'] * 0.7)} token，粗估）："
                    f"状态 {stats['state_chars']} · 行囊 {stats['inventory_chars']} · 剧情 {stats['story_chars']}"
                    f" · 原文 {stats['lore_chars']} · 历史 {stats['history_chars']} · 记忆 {stats.get('memory_chars', 0)} 字")
            if stats["system_chars"] > 2500:
                text += "  ⚠ 小模型上下文可能吃紧"
            self.ctx_stats_label.configure(text=text, fg=TEAL)
        except Exception as e:
            try:
                self.ctx_stats_label.configure(text="占用预估暂不可用：" + str(e)[:90], fg=GOLD_SOFT)
            except Exception:
                pass

    def _preview_context(self):
        try:
            _cfg, msgs, stats, state = self._context_preview_messages()
        except Exception as e:
            messagebox.showerror("无法预览", str(e), parent=self)
            return
        win = tk.Toplevel(self)
        win.title("预览发送给模型的资料 · 只读，不会发送")
        win.configure(bg=BG)
        win.geometry(font_setup.geom(self, 1040, 760))
        win.transient(self)
        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(top, text="预览：本次将发送给模型的资料", bg=BG, fg=GOLD,
                 font=(FONT_T, 12, "bold")).pack(anchor="w")
        state_txt = "实时游戏已接入" if state else "当前未接入游戏，按空状态预览"
        tk.Label(top, text=(f"共 {stats['messages']} 条消息 · 约 {stats['total_chars']} 字 · "
                            f"状态 {stats['state_chars']} / 行囊 {stats['inventory_chars']} / "
                            f"剧情 {stats['story_chars']} / 原文 {stats['lore_chars']} / "
                            f"历史 {stats['history_chars']} / 记忆 {stats.get('memory_chars', 0)} 字 · {state_txt}"),
                 bg=BG, fg=MUTED, font=(FONT, 8), justify="left", wraplength=990).pack(anchor="w", pady=(2, 0))
        tk.Label(top, text="这只是把即将发送的字符串显示出来；不会调用模型、不会发网络请求、不会修改配置或存档。",
                 bg=BG, fg=DIM, font=(FONT, 8)).pack(anchor="w", pady=(2, 0))
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(4, 6))
        txt = tk.Text(body, bg=PANEL, fg=TEXT, insertbackground=GOLD, relief="flat",
                      wrap="word", font=(FONT, 9), padx=12, pady=10)
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        names = {"system": "SYSTEM 系统提示词", "user": "USER 旅人（历史 / 当前问题）",
                 "assistant": "ASSISTANT 艾琳（历史回答）"}
        for m in msgs:
            role = m.get("role", "?")
            txt.insert("end", f"╔═══ {names.get(role, role)} · {len(m.get('content', ''))} 字 ═══╗\n", "head")
            txt.insert("end", (m.get("content") or "") + "\n\n")
        txt.tag_configure("head", foreground=TEAL, font=(FONT_T, 9, "bold"))
        txt.configure(state="disabled")
        foot = tk.Frame(win, bg=BG)
        foot.pack(fill="x", padx=16, pady=(0, 12))
        tk.Label(foot, text="资料已按开关裁剪；{area} 等快捷占位符取自实时状态。若显示“没有启用”，就是该资料不会发送。",
                 bg=BG, fg=DIM, font=(FONT, 8)).pack(side="left")
        _btn(foot, "关闭预览", win.destroy).pack(side="right")

    # ------------------------------------------------------------------ actions
    def _reset_prompt(self):
        self.prompt_text.delete("1.0", "end")
        self.prompt_text.insert("1.0", ai_config.DEFAULT_PROMPT)
        self.save_note.configure(text="已恢复默认提示词到编辑框，点击「保存设置」后生效。", fg=GOLD_SOFT)

    def _copy_prompt(self):
        self.clipboard_clear()
        self.clipboard_append(self.prompt_text.get("1.0", "end-1c"))
        self.save_note.configure(text="当前提示词已复制到剪贴板。", fg=GOLD_SOFT)

    def _reset_personality(self):
        self.personality_text.delete("1.0", "end")
        self.personality_text.insert("1.0", ai_config.DEFAULT_PERSONALITY_PROMPT)
        self.save_note.configure(text="已恢复默认性格提示词到编辑框，点击「保存设置」后生效。", fg=GOLD_SOFT)

    def _copy_personality(self):
        self.clipboard_clear()
        self.clipboard_append(self.personality_text.get("1.0", "end-1c"))
        self.save_note.configure(text="当前性格提示词已复制到剪贴板。", fg=GOLD_SOFT)

    def _prompt_help(self):
        messagebox.showinfo(
            "提示词帮助",
            "艾琳会把下面的占位符替换成真实资料：\n\n"
            "{state}      实时状态；{inventory}  行囊与装备\n"
            "{story}      当前剧情/对白 OCR；{lore} 本地游戏文本\n"
            "{personality} 独立的性格提示词层（不写该占位符时固定接在主提示词后面）\n"
            "{area} {turn} {date} {clock} {hp} {gold}\n\n"
            "「艾琳的性格提示词」是主提示词下面单独的一层，可以在编辑框里直接改，\n"
            "也可以留空暂时关闭；它不影响性格表、记忆和短期心情。\n"
            "在上方页签「上下文过滤器」可以开关每一类资料并设置对话历史轮数。\n"
            "资料只影响发给模型的文字，不会改动存档。",
            parent=self)

    def _clear_dialogue(self):
        self.dialogue_text.delete("1.0", "end")
        self.save_note.configure(text="已清空补充要求，点击「保存设置」后生效。", fg=GOLD_SOFT)

    def _test_current(self):
        if self._testing:
            return
        self._testing = True
        self.test_btn.configure(state="disabled")
        self.test_note.configure(text="正在检查连接…", fg=GOLD_SOFT)
        p = self._form_provider()
        try:
            tmo = max(3.0, min(10.0, float(p.get("timeout") or 10)))
        except Exception:
            tmo = 5.0

        def run():
            try:
                res = ai_backend.probe(p, timeout=tmo)
            except Exception as e:
                res = {"ok": False, "message": str(e)}
            self.test_q.put(res)

        threading.Thread(target=run, daemon=True).start()

    def _poll(self):
        if not self._alive:
            return
        try:
            self._refresh_skin_controls()
        except Exception:
            pass
        try:
            while True:
                try:
                    res = self.test_q.get_nowait()
                except queue.Empty:
                    break
                self._testing = False
                self.test_btn.configure(state="normal")
                self.test_note.configure(text=res.get("message", ""),
                                         fg=TEAL if res.get("ok") else ROSE)
        except Exception:
            pass
        try:
            self.after(120, self._poll)
        except tk.TclError:
            pass

    def _save(self):
        mgr = getattr(self.app, "l2d_skins", None)
        try:
            skin_snap = mgr.snapshot() if mgr is not None else None
        except Exception:
            skin_snap = None
        if skin_snap and (skin_snap.get("busy")
                          or skin_snap.get("phase") in ("loading", "switching")):
            self.save_note.configure(text="Live2D 皮肤正在切换，请稍候再保存。",
                                     fg=GOLD_SOFT)
            return
        self._store_current()
        p = self.providers[self.selected_idx]
        if not str(p.get("name") or "").strip():
            self.save_note.configure(text="请先给这个配置起个名字。", fg=ROSE)
            return
        problem = ai_backend.config_problem(p)
        if problem:
            self.save_note.configure(text="当前选中的 API 还不能保存：" + problem + "。", fg=ROSE)
            return
        try:
            temp = float(p["temperature"])
            max_tokens = int(float(p["max_tokens"]))
            timeout = float(p["timeout"])
            ctx = int(float(p.get("num_ctx") or 0))
            turns = int(self.v_turns.get())
            turn_chars = int(self.v_turn_chars.get())
            inv_max = int(self.v_inv_max.get())
            story_max = int(self.v_story_chars.get())
            proactive_turns = int(float(self.v_proactive_turns.get()))
            interaction_chars = int(float(self.v_interaction_chars.get()))
            voice_speed = float(self.v_voice_speed.get())
            voice_output = self.v_voice_output.get() or "speakers"
            if voice_output not in ("speakers", "bluetooth"):
                raise ValueError("请选择电脑音响或蓝牙耳机")
            reply_language = self.v_lang.get() or "zh"
            if reply_language not in ("zh", "ja"):
                raise ValueError("请选择简体中文文字，或中文文字加日语语音")
            if not (0.70 <= voice_speed <= 1.30):
                raise ValueError("语音语速应在 0.70~1.30 之间")
            if not (0.0 <= temp <= 2.0):
                raise ValueError("temperature 应在 0~2 之间")
            if not (1 <= max_tokens <= 8192):
                raise ValueError("max_tokens 应在 1~8192 之间")
            if not (3 <= timeout <= 600):
                raise ValueError("timeout 应在 3~600 秒之间")
            if ctx and not (512 <= ctx <= 32768):
                raise ValueError("num_ctx 应在 512~32768 之间")
            if not (0 <= turns <= 20):
                raise ValueError("历史轮数应在 0~20 之间")
            if not (80 <= turn_chars <= 300):
                raise ValueError("每条历史最多字数应在 80~300 之间")
            if not (1 <= inv_max <= 99):
                raise ValueError("最多发送物品应在 1~99 格之间")
            if not (80 <= story_max <= 600):
                raise ValueError("剧情最多字数应在 80~600 之间")
            if not (5 <= proactive_turns <= 999):
                raise ValueError("主动搭话的回合数应在 5~999 之间")
            if not (10 <= interaction_chars <= 120):
                raise ValueError("触碰回应字数应在 10~120 之间")
        except (ValueError, TypeError) as e:
            self.save_note.configure(text=f"数字格式不对：{e}", fg=ROSE)
            return
        p.update({"temperature": temp, "max_tokens": max_tokens,
                  "timeout": timeout, "num_ctx": ctx})
        self.providers[self.selected_idx] = p
        for i, pp in enumerate(self.providers):
            if i == self.selected_idx:
                continue
            try:
                pp["temperature"] = float(pp.get("temperature", 0.65))
                pp["max_tokens"] = int(float(pp.get("max_tokens", 500)))
                pp["timeout"] = float(pp.get("timeout", 120))
                pp["num_ctx"] = int(float(pp.get("num_ctx") or 0))
            except (TypeError, ValueError):
                pass
        self.cfg["providers"] = self.providers
        self.cfg["active"] = self.providers[0].get("id")
        self.cfg["version"] = 2
        self.cfg.pop("fallback_to_local", None)
        self.cfg["context"] = self._collect_context()
        self.cfg["prompt_template"] = self.prompt_text.get("1.0", "end-1c")
        self.cfg["personality_prompt"] = self.personality_text.get("1.0", "end-1c").strip()
        self.cfg["custom_dialogue"] = self.dialogue_text.get("1.0", "end-1c").strip()
        self.cfg["auto_open_with_game"] = bool(self.v_auto_game.get())
        self.cfg["splash"] = {"enabled": bool(self.v_splash.get())}
        self.cfg["map"] = {"auto_jump": bool(self.v_map_jump.get())}
        self.cfg["companion"] = {
            "proactive_enabled": bool(self.v_proactive.get()),
            "proactive_turns": proactive_turns,
        }
        self.cfg["interaction"] = {"max_chars": interaction_chars}
        self.cfg["language"] = {
            "reply_language": reply_language,
            "show_translation": True,
        }
        self.cfg["voice"] = {
            "enabled": bool(self.v_voice_enabled.get()),
            "bubble_enabled": bool(self.v_bubble_enabled.get()),
            "speed": voice_speed,
            "output": voice_output,
        }
        chosen_id = self._l2d_skin_ids.get(self.v_l2d_skin.get(), "")
        old_skin = live2d_link.normalize_current_skin(
            str(self.l2d_cfg.get("current_skin") or ""))
        pending_skin = ""
        if chosen_id and bool(self.v_l2d_enabled.get()) and skin_snap:
            if chosen_id == str(skin_snap.get("current") or ""):
                # 后端现在就是它：不需要再 POST，可以直接把 current_skin 记为实际值。
                old_skin = chosen_id
            elif skin_snap.get("phase") == "ready":
                # 只有后端成功回执后才由主窗口把 current_skin 写回文件。
                pending_skin = chosen_id
        l2d_new = live2d_link.normalize_config({
            "enabled": bool(self.v_l2d_enabled.get()),
            "base_url": self.v_l2d_url.get(),
            "token": self.v_l2d_token.get(),
            "pet_exe": str(self.l2d_cfg.get("pet_exe") or ""),
            "current_skin": old_skin,
        })
        l2d_problem = live2d_link.config_problem(l2d_new)
        if l2d_problem:
            self.save_note.configure(text="Live2D 桌宠：" + l2d_problem, fg=ROSE)
            return
        try:
            ai_config.save_config(self.cfg)
        except OSError as e:
            self.save_note.configure(text=f"保存失败：{e}", fg=ROSE)
            return
        try:
            live2d_link.save_config(l2d_new)
        except OSError as e:
            self.save_note.configure(text="Live2D 桌宠配置保存失败：" + str(e), fg=ROSE)
            return
        if pending_skin and mgr is not None:
            try:
                mgr.queue_switch(pending_skin)
            except Exception:
                pass
        try:
            self.app.on_settings_saved(self.cfg)
        except Exception:
            pass
        self._close()
