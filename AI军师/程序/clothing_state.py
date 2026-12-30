# -*- coding: utf-8 -*-
"""艾琳的衣物状态：三层状态 + 事件校验 + 超时/移动回退。

三层严格分开（需求二）：
1. wardrobe            —— 艾琳拥有的衣物清单，持久保存。
2. baseline            —— 长期当前穿戴，持久保存；长期衣柜界面只显示这一层。
3. temporary_overrides —— 只在会话内存里，绝不落盘，也不改 baseline。

对话（`[[CLOTH:…]]` 标记）和衣柜界面的按钮走同一个 apply_event()，
没有第二套状态，也没有第二套校验。

本模块只用标准库；不联网、不写游戏存档。
"""
from __future__ import annotations

import base64
import copy
import json
from pathlib import Path
import re
import shutil
import time

import clothing_icons

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
STATE_FILE = ROOT / "配置" / "衣物状态.json"
CHARACTER_IMAGE = ROOT / "素材" / "表情" / "艾琳_基准.png"
ICON_DIR = clothing_icons.ICON_DIR

# 槽位：固定十格。新槽位只是换装分类，不参与任何战斗/属性计算。
SLOTS = (
    ("hat", "帽子"),
    ("top", "上装"),
    ("outer", "外套"),
    ("cloak", "披风"),
    ("bottom", "下装"),
    ("underwear", "内衣"),
    ("panties", "内裤"),
    ("socks", "袜子"),
    ("shoes", "鞋"),
    ("accessory", "饰品"),
)
SLOT_NAMES = dict(SLOTS)
SLOT_ORDER = [key for key, _name in SLOTS]

MARKER_OPEN = "[[CLOTH:"
MAX_EVENTS_PER_REPLY = 6
MAX_ITEM_NAME = 24
INFO_FIELDS = (
    ("material", "材质"),
    ("comfort", "舒适度"),
    ("description", "说明"),
)
INFO_KEYS = tuple(key for key, _label in INFO_FIELDS)
INFO_LABELS = dict(INFO_FIELDS)
INFO_MAX_LENGTHS = {
    "material": 120,
    "comfort": 160,
    "description": 500,
}

DEFAULT_CONFIG = {
    "enabled": True,
    "idle_game_minutes": 10,          # T_IDLE：游戏内活跃时间空闲多少分钟后回退
    "topic_idle_turns": 8,            # N：多少轮没有衣物事件算话题中断
    "move_radius": 12,                # R_MOVE：大地图格距离超过多少格算大幅移动
    "reset_on_area_change": True,     # 跨场景（area / 地图层变化）也算大幅移动
    "max_game_minutes_per_tick": 120,  # 单帧最多记多少游戏分钟，防睡觉/读档一次跳几天
    "log_limit": 60,
}

# 首次运行的初始衣柜：按艾琳默认立绘里能看清的衣物建档。
# 信息只是材质、体感和外观描述（气味写进“说明”），没有攻击、防御、幸运等数值。
DEFAULT_WARDROBE = [
    {
        "id": "shirt_cream", "name": "米白衬衣", "slots": ["top"],
        "source": "默认立绘", "price": None, "icon": "shirt_cream.png",
        "info": {
            "material": "米白色亚麻布，织纹细密，袖口和领边用同色线收了边。",
            "comfort": "柔软透气，长袖不箍手臂；腰间的带子系久了，会留下浅浅的压痕。",
            "description": "贴身的米白长袖衬衣，领口微敞，衣摆在腰带下分开垂到大腿，利落又方便赶路。气味：晒过的棉麻味，混着一点很淡的皂角清香。",
        },
    },
    {
        "id": "leather_cuirass", "name": "棕色皮胸甲", "slots": ["outer"],
        "source": "默认立绘", "price": None, "icon": "leather_cuirass.png",
        "info": {
            "material": "鞣软的棕色牛皮，胸口是短款束身剪裁，肩头和两侧前臂配着同色护皮。",
            "comfort": "软皮贴着胸口，抬臂时肩甲会轻轻碰一下；护臂挡风，但牛皮不透气，走久了会有点闷。",
            "description": "斜襟搭扣的棕色短皮胸甲，肩上覆着单肩护甲，前臂有皮护臂；底下衬着米白衣料，显得很精神。气味：旧皮革、皮革油和一点野外风尘的味道。",
        },
    },
    {
        "id": "cloak_moss", "name": "墨绿连帽披风", "slots": ["cloak"],
        "source": "默认立绘", "price": None, "icon": "cloak_moss.png",
        "info": {
            "material": "墨绿色厚羊毛毡，兜帽内里是同色粗布，边缘手缝了细密的暗线。",
            "comfort": "披上很挡风，肩背暖融融的；分量不轻，大步跑时下摆会兜起风，雨天兜帽会有点闷。",
            "description": "宽大的墨绿长披风，兜帽自然垂在肩后，布褶一路落到小腿；走动时像一小片树荫跟着她。气味：雨后树叶和潮土的味道，还带着仓库里淡淡的樟木香。",
        },
    },
    {
        "id": "shorts_umber", "name": "深棕短裤", "slots": ["bottom"],
        "source": "默认立绘", "price": None, "icon": "shorts_umber.png",
        "info": {
            "material": "深棕色厚棉斜纹布，针脚密实，裤脚折边压得平平整整。",
            "comfort": "贴身但不勒，跨步、抬腿都自在；大半藏在衣摆下面，走路时布料轻轻摩擦。",
            "description": "藏在米白衣摆下的深棕色短裤，没有多余装饰，方便活动，也耐得住一路的风尘。气味：晒干后的暖棉布味，隐约有一点青草气。",
        },
    },
    {
        "id": "boots_wanderer", "name": "棕色皮长靴", "slots": ["shoes"],
        "source": "默认立绘", "price": None, "icon": "boots_wanderer.png",
        "info": {
            "material": "深棕色软牛皮，靴口和脚踝都缝着带扣皮带，鞋底纳得厚实。",
            "comfort": "靴筒贴住小腿，走热了会更合脚；皮面起初略硬，鞋底踏在地上很稳。",
            "description": "及膝的棕色旧皮靴，靴筒上有搭扣，鞋面留着浅浅折痕，像已经陪她走过许多路。气味：鞋油和尘土的味道，靴筒里还留着一点干草香。",
        },
    },
]

DEFAULT_BASELINE = {
    "top": "shirt_cream",
    "outer": "leather_cuirass",
    "cloak": "cloak_moss",
    "bottom": "shorts_umber",
    "shoes": "boots_wanderer",
}

# 旧版默认值只用于识别“从没改过的旧初始衣柜”，并做一次不丢数据的迁移。
_LEGACY_WARDROBE = [
    {"id": "hat_black", "name": "黑帽", "slots": ["hat"], "source": "初始", "price": None},
    {"id": "coat_green", "name": "绿袍", "slots": ["top"], "source": "初始", "price": None},
    {"id": "jacket_brown", "name": "夹克", "slots": ["outer"], "source": "初始", "price": None},
    {"id": "pants_grey", "name": "裤子", "slots": ["bottom"], "source": "初始", "price": None},
    {"id": "boots_leather", "name": "靴子", "slots": ["shoes"], "source": "初始", "price": None},
    {"id": "cloak_yellow", "name": "黄色斗篷", "slots": ["cloak"], "source": "初始", "price": None},
]
_LEGACY_BASELINE = {
    "hat": "hat_black", "top": "coat_green", "outer": "jacket_brown",
    "cloak": None, "bottom": "pants_grey", "shoes": "boots_leather",
    "accessory": None,
}
STATE_VERSION = 4
_OUTFIT_MIGRATION_VERSION = 3   # v3 起是按艾琳默认立绘整理过的五件
_ICON_BACKFILL_VERSION = 3      # 只给 v2 及更早的默认衣物补过图标


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _raw_state_version(raw):
    try:
        return int((raw or {}).get("version", 1) or 1)
    except (TypeError, ValueError, AttributeError):
        return 1


def _migrate_legacy_scent_info(value):
    """把旧版独立的 scent 文本并入说明；只返回副本，不动调用方数据。

    返回 (新的 info, 是否真的移动了气味文字)。旧字段一定会被移除，
    空值、非文字值不会写进说明。
    """
    if not isinstance(value, dict) or "scent" not in value:
        return value, False
    info = copy.deepcopy(value)
    scent = info.pop("scent", "")
    if not isinstance(scent, str):
        scent = ""
    scent = re.sub(r"\s+", " ", scent).strip()
    if not scent:
        return info, False
    desc = info.get("description", "")
    if not isinstance(desc, str):
        desc = ""
    desc = re.sub(r"\s+", " ", desc).strip()
    if desc and desc[-1] not in "。！？!?…；;":
        desc += "。"
    info["description"] = desc + "气味：" + scent
    return info, True


def _clean_name(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _normalise_name(value):
    return _clean_name(value).casefold()


_TRUE_WORDS = {"1", "true", "yes", "on", "是", "开", "开启"}
_FALSE_WORDS = {"0", "false", "no", "off", "否", "关", "关闭"}


def _coerce_bool(value, default):
    """只把明确的真假值转成 bool；尤其不能让字符串 "false" 变成 True。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        word = value.strip().casefold()
        if word in _TRUE_WORDS:
            return True
        if word in _FALSE_WORDS:
            return False
    return bool(default)


def _slot_label(slot):
    return SLOT_NAMES.get(slot, str(slot or "未分槽"))


def empty_item_info():
    return {key: "" for key in INFO_KEYS}


def clean_item_info(value, strict=False):
    """只留材质、舒适度、说明，折叠空白并去掉未知字段；返回 (info, 错误说明)。

    衣柜只记录换装观感：不接受攻击、防御、价格之类会变成数值玩法的字段。
    非字符串的数值会被忽略（宽松读盘）或拒绝（界面/API 写入）。
    """
    raw = value if isinstance(value, dict) else {}
    out = {}
    for key, label in INFO_FIELDS:
        field = raw.get(key, "")
        if field is None:
            field = ""
        if not isinstance(field, str):
            if strict:
                return empty_item_info(), f"“{label}”只能填写文字，不能填数值或属性。"
            field = ""
        text = re.sub(r"\s+", " ", field).strip()
        limit = INFO_MAX_LENGTHS[key]
        if len(text) > limit:
            if strict:
                return empty_item_info(), f"“{label}”写得太长了（最多 {limit} 个字）。"
            text = text[:limit].rstrip()
        out[key] = text
    return out, ""


def _clean_slots(slots):
    out = []
    for slot in slots or []:
        if slot in SLOT_NAMES and slot not in out:
            out.append(slot)
    return out


class ClothingState:
    """艾琳衣物的唯一状态入口：对话事件和界面按钮都调 apply_event()。"""

    def __init__(self, path=None, auto_load=True, icon_dir=None):
        self.path = Path(path) if path else STATE_FILE
        self.icon_dir = Path(icon_dir) if icon_dir is not None else ICON_DIR
        self._config = dict(DEFAULT_CONFIG)
        self._wardrobe = copy.deepcopy(DEFAULT_WARDROBE)
        self._baseline = dict(DEFAULT_BASELINE)
        for slot in SLOT_ORDER:          # 十个槽位都要有键：没穿就是 None
            self._baseline.setdefault(slot, None)
        self._draft = {}
        self._pending = []          # 想穿但衣柜里没有：待获取
        self._log = []
        # —— 以下只在内存里，不落盘 ——
        self._overrides = {}
        self._anchor = None
        self._last_game_minutes = None
        self._idle_minutes = 0.0
        self._rounds_since_event = 0
        self._last_reset = ""
        self._loaded = False
        self._load_error = ""
        self._load_blocked = False
        self._backup_path = ""
        self._last_save_error = ""
        if auto_load:
            self.load()

    # ------------------------------------------------------------------ 存取
    def load(self):
        self._load_error = ""
        self._load_blocked = False
        self._backup_path = ""
        try:
            raw_text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            self._loaded = True
            self.save()          # 首次运行：把默认衣柜写出来，方便手工改
            return self
        except OSError as exc:
            return self._fail_load(f"读取失败：{exc}")
        try:
            raw = json.loads(raw_text)
        except ValueError as exc:
            return self._fail_load(f"JSON 格式损坏：{exc}")
        if not isinstance(raw, dict):
            return self._fail_load("文件顶层不是 JSON 对象")
        raw_version = _raw_state_version(raw)
        cfg = raw.get("config")
        if isinstance(cfg, dict):
            for key, default in DEFAULT_CONFIG.items():
                value = cfg.get(key, default)
                if isinstance(default, bool):
                    self._config[key] = _coerce_bool(value, default)
                elif isinstance(default, int):
                    try:
                        self._config[key] = int(value)
                    except (TypeError, ValueError):
                        self._config[key] = default
                else:
                    self._config[key] = value
        wardrobe = raw.get("wardrobe")
        moved_legacy_scent = False
        if isinstance(wardrobe, list):
            items = []
            for item in wardrobe:
                if not isinstance(item, dict):
                    continue
                name = _clean_name(item.get("name"))
                if not name:
                    continue
                iid = _clean_name(item.get("id")) or name
                slots = _clean_slots(item.get("slots"))
                raw_info = item.get("info")
                if raw_version < STATE_VERSION:
                    raw_info, moved_here = _migrate_legacy_scent_info(raw_info)
                    moved_legacy_scent = moved_legacy_scent or moved_here
                info, _ignored = clean_item_info(raw_info)
                icon = clothing_icons.normalize_icon_name(item.get("icon"))
                items.append({"id": iid, "name": name, "slots": slots or [SLOT_ORDER[0]],
                              "source": str(item.get("source") or "未知"),
                              "price": item.get("price"), "icon": icon, "info": info})
            # 空列表也是用户有意保留的衣柜，不能悄悄换回默认服装。
            self._wardrobe = items
        baseline = raw.get("baseline")
        if isinstance(baseline, dict):
            self._baseline = {}
            for slot in SLOT_ORDER:
                value = baseline.get(slot)
                self._baseline[slot] = _clean_name(value) or None
        self._draft = raw.get("draft") if isinstance(raw.get("draft"), dict) else {}
        self._pending = [p for p in (raw.get("pending") or []) if isinstance(p, dict)]
        self._settle_pending()
        self._log = [x for x in (raw.get("log") or []) if isinstance(x, dict)]
        migrated = False
        if moved_legacy_scent:
            self._log_event({"source": "系统", "type": "scent_moved_to_description",
                             "result": "ok",
                             "note": "旧版衣物资料里的气味已并入“说明”；气味不再单独列项。"})
            migrated = True
        if self._is_untouched_legacy(raw):
            self._wardrobe = copy.deepcopy(DEFAULT_WARDROBE)
            self._baseline = {slot: DEFAULT_BASELINE.get(slot) for slot in SLOT_ORDER}
            self._log_event({"source": "系统", "type": "default_outfit_updated",
                             "result": "ok",
                             "note": "初始衣柜已按艾琳默认立绘换成米白衬衣、皮胸甲、墨绿披风、短裤和皮长靴。"})
            migrated = True
        if self._backfill_default_icons(raw):
            migrated = True
        self._loaded = True
        if migrated or raw_version < STATE_VERSION:
            self.save()
        return self

    def _backfill_default_icons(self, raw):
        """v2 初始衣物还没有图标；只给仍沿用默认 id 的空图标补上原创小图。

        不碰名称、槽位、资料、基准、自定义衣物或用户后来清掉的图标：
        版本到 3 以后就视为用户已接管，不再回填。
        """
        if _raw_state_version(raw) >= _ICON_BACKFILL_VERSION:
            return False
        defaults = {item["id"]: item.get("icon") for item in DEFAULT_WARDROBE}
        changed = False
        for item in self._wardrobe:
            icon = defaults.get(item.get("id"))
            if icon and not item.get("icon"):
                item["icon"] = icon
                changed = True
        if changed:
            self._log_event({"source": "系统", "type": "default_icons_added",
                             "result": "ok",
                             "note": "已为沿用初始衣柜的艾琳默认衣物补上像素小图标。"})
        return changed

    def _is_untouched_legacy(self, raw):
        """只迁移仍由旧初始六件占位、没有自定义新增/草稿/待获取的衣柜。

        旧版里初始六件可以在七个旧槽内换着穿（例如把黄色斗篷设为长期），
        这仍只是那套占位衣物；用户自己新增过衣物、留过草稿或待获取时一律不碰。
        """
        if _raw_state_version(raw) >= _OUTFIT_MIGRATION_VERSION:
            return False
        if (raw.get("draft") or {}).get("slots"):
            return False
        if raw.get("pending"):
            return False
        if len(self._wardrobe) != len(_LEGACY_WARDROBE):
            return False
        for got, want in zip(self._wardrobe, _LEGACY_WARDROBE):
            if got.get("id") != want["id"] or got.get("name") != want["name"]:
                return False
            if got.get("slots") != want["slots"] or got.get("source") != want["source"]:
                return False
        for slot in SLOT_ORDER:
            worn = self._baseline.get(slot)
            if worn is None:
                continue
            if worn != _LEGACY_BASELINE.get(slot):
                return False
        return True

    def _fail_load(self, reason):
        """读档失败：保留原文件并另存一份证据；在用户修复前禁止写盘。"""
        self._loaded = True
        self._load_blocked = True
        self._load_error = f"衣物状态文件无法读取（{reason}）。原文件未改动，已暂停写入衣柜。"
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = self.path.with_name(self.path.name + f".损坏-{stamp}")
            n = 1
            while backup.exists():
                backup = self.path.with_name(self.path.name + f".损坏-{stamp}-{n}")
                n += 1
            shutil.copy2(self.path, backup)
            self._backup_path = str(backup)
            self._load_error += f"损坏档副本：{backup.name}。"
        except OSError:
            # 备份失败也不能覆盖原文件；错误信息仍然保留。
            pass
        return self

    @property
    def load_error(self):
        return self._load_error

    @property
    def storage_blocked(self):
        return self._load_blocked

    def _take_snapshot(self):
        """给一次写操作留回退点：保存失败时，内存也必须回到写入前。"""
        names = (
            "_config", "_wardrobe", "_baseline", "_draft", "_pending", "_log",
            "_overrides", "_anchor", "_last_game_minutes", "_idle_minutes",
            "_rounds_since_event", "_last_reset",
        )
        return {name: copy.deepcopy(getattr(self, name)) for name in names}

    def _restore_snapshot(self, snapshot):
        for name, value in snapshot.items():
            setattr(self, name, copy.deepcopy(value))

    def _save_failed_result(self):
        """保存失败的统一回执：不能把没落盘的改动说成已完成。"""
        if self._load_blocked and self._load_error:
            detail = self._load_error
        else:
            detail = ("请检查衣物状态文件是否只读、被占用，或磁盘空间不足；"
                      "本次操作不会写进历史，也不会假装成功。")
        return {"ok": False, "status": "save_failed",
                "message": "衣物状态保存失败，本次改动没有生效。" + detail}

    def save(self):
        self._last_save_error = ""
        if self._load_blocked:
            self._last_save_error = "衣物状态文件读取失败，已暂停写入"
            return False
        payload = {
            "version": STATE_VERSION,
            "updated_at": _now(),
            "config": self._config,
            "wardrobe": self._wardrobe,
            "baseline": self._baseline,
            "draft": self._draft,
            "pending": self._pending[-20:],
            "log": self._log[-int(self._config.get("log_limit", 60)):],
        }
        tmp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
            return True
        except OSError as exc:
            self._last_save_error = str(exc)
            try:
                tmp.unlink()
            except OSError:
                pass
            return False

    # ------------------------------------------------------------------ 只读
    @property
    def enabled(self):
        return _coerce_bool(self._config.get("enabled", True), True)

    @property
    def config(self):
        return dict(self._config)

    def set_config(self, **kwargs):
        snapshot = self._take_snapshot()
        was_enabled = self.enabled
        for key, value in kwargs.items():
            if key in DEFAULT_CONFIG:
                default = DEFAULT_CONFIG[key]
                if isinstance(default, bool):
                    self._config[key] = _coerce_bool(value, self._config.get(key, default))
                else:
                    self._config[key] = value
        if was_enabled and not self.enabled:
            # 总开关关闭 = 整套衣物层停用：尚未落盘的临时穿脱一并取消。
            self._reset("衣物开关已关闭")
        if not self.save():
            self._restore_snapshot(snapshot)
            return self._save_failed_result()
        return {"ok": True, "status": "ok", "message": "衣物设置已保存。",
                "config": self.config}

    @property
    def wardrobe(self):
        return copy.deepcopy(self._wardrobe)

    @property
    def baseline(self):
        return dict(self._baseline)

    def overrides(self):
        return {slot: dict(v) for slot, v in self._overrides.items()}

    def items_for_slot(self, slot):
        return [dict(x) for x in self._wardrobe if slot in (x.get("slots") or [])]

    def _settle_pending(self):
        """待获取只留“衣柜里还没有”的有效条目；同名同槽只留一条。"""
        cleaned, cleared, seen = [], [], set()
        for raw in self._pending:
            if not isinstance(raw, dict):
                continue
            item = _clean_name(raw.get("item") or raw.get("name"))
            slot = _clean_name(raw.get("slot"))
            if not item or slot not in SLOT_NAMES:
                continue
            if self.find_item(item) is not None:
                cleared.append(item)
                continue
            key = (slot, _normalise_name(item))
            if key in seen:
                continue
            seen.add(key)
            entry = {"slot": slot, "item": item}
            at = _clean_name(raw.get("at"))
            if at:
                entry["at"] = at
            cleaned.append(entry)
        self._pending = cleaned
        return cleared

    def pending_items(self):
        """待获取清单的只读副本；衣柜里已经有的会自动移出。"""
        self._settle_pending()
        return [{"slot": p["slot"], "item": p["item"], "label": _slot_label(p["slot"]),
                 "at": p.get("at", "")} for p in self._pending]

    def pending_names(self):
        return [p["item"] for p in self.pending_items()]

    def find_item(self, key):
        """按 id 或中文名找衣柜里的衣物；找不到返回 None。"""
        target = _normalise_name(key)
        if not target:
            return None
        for item in self._wardrobe:
            if _normalise_name(item.get("id")) == target or _normalise_name(item.get("name")) == target:
                return copy.deepcopy(item)
        return None

    def item_info(self, item_key):
        """某件衣物的三项文字资料（材质、舒适度、说明）；找不到时返回空白的资料，不会补造内容。"""
        item = self.find_item(item_key)
        info, _ignored = clean_item_info((item or {}).get("info"))
        return info

    def item_icon(self, item_key):
        item = self.find_item(item_key)
        return clothing_icons.normalize_icon_name((item or {}).get("icon"))

    def item_name(self, item_id):
        if not item_id:
            return ""
        item = self.find_item(item_id)
        return str(item.get("name")) if item else str(item_id)

    def item_slot(self, item_id):
        item = self.find_item(item_id)
        if not item:
            return None
        slots = item.get("slots") or []
        return slots[0] if slots else None

    def slot_of_item_or_name(self, item_key, slot=None):
        """把“某件衣物/某个名字”落到槽位上；不接受猜不出来的名字。"""
        if slot in SLOT_NAMES:
            return slot
        item = self.find_item(item_key)
        if item and item.get("slots"):
            return item["slots"][0]
        # 只在当前临时状态里出现过的名字（例如“帽子”指的是基线那顶黑帽）
        key = _normalise_name(item_key)
        for slot_key, _label in SLOTS:
            if key and key == _normalise_name(_slot_label(slot_key)):
                return slot_key
            base = self._baseline.get(slot_key)
            if base and key in (_normalise_name(base), _normalise_name(self.item_name(base))):
                return slot_key
            ov = self._overrides.get(slot_key) or {}
            if key and key in (_normalise_name(ov.get("item")), _normalise_name(ov.get("name"))):
                return slot_key
        return None

    def effective(self, slot):
        """某个槽位此刻的实际情况：临时覆盖优先，否则用长期基准。"""
        ov = self._overrides.get(slot) or {}
        state = str(ov.get("state") or "")
        if state == "off":
            return {"state": "off", "item": ov.get("item") or self._baseline.get(slot),
                    "name": ov.get("name") or self.item_name(ov.get("item") or self._baseline.get(slot)),
                    "location": ov.get("location") or "手中"}
        if state == "on":
            item_id = ov.get("item") or self._baseline.get(slot)
            return {"state": "on", "item": item_id, "name": ov.get("name") or self.item_name(item_id),
                    "location": ""}
        item_id = self._baseline.get(slot)
        return {"state": "on" if item_id else "empty", "item": item_id,
                "name": self.item_name(item_id), "location": ""}

    def temporary_diff(self):
        """临时状态区要显示的内容：只列和长期基准不一样的槽位。"""
        out = []
        for slot in SLOT_ORDER:
            eff = self.effective(slot)
            base = self._baseline.get(slot)
            if eff["state"] == "off":
                out.append({"slot": slot, "label": _slot_label(slot), "state": "off",
                            "item": eff["item"], "name": eff["name"],
                            "location": eff.get("location") or "手中"})
            elif eff["state"] == "on" and eff["item"] != base:
                out.append({"slot": slot, "label": _slot_label(slot), "state": "on",
                            "item": eff["item"], "name": eff["name"], "location": ""})
        return out

    def has_temporary(self):
        return bool(self.temporary_diff())

    def brief(self):
        """注入提示词的两行短摘要；没穿过临时状态时只说基准。"""
        base_parts = [f"{_slot_label(slot)}={self.item_name(self._baseline.get(slot))}"
                      for slot in SLOT_ORDER if self._baseline.get(slot)]
        lines = ["艾琳基准：" + ("、".join(base_parts) if base_parts else "（尚未确认）") + "。"]
        diff = self.temporary_diff()
        if diff:
            parts = []
            for d in diff:
                if d["state"] == "off":
                    parts.append(f"{d['label']}（{d['name']}）已脱下在{d['location']}")
                else:
                    parts.append(f"{d['label']}临时换成{d['name']}")
            lines.append("当前临时：" + "、".join(parts) + "。")
        return "\n".join(lines)

    def prompt_block(self):
        """本轮临时资料：衣物摘要 + 规则 + 标记格式（不写配置、不写记忆）。"""
        if not self.enabled:
            return ""
        wardrobe_names = "、".join(x.get("name", "") for x in self._wardrobe if x.get("name"))
        pending_parts = [f"{_slot_label(p['slot'])}={p['item']}" for p in self.pending_items()]
        lines = [
            "【艾琳的衣物｜三层状态，只认这套接口】",
            self.brief(),
            "衣物问题只以本轮上面的状态为准：对话历史里旧的外观描述、已脱下或正穿着的说法都可能已经过时，不要照旧回答或重复操作。",
            f"衣柜里现有：{wardrobe_names or '（空）'}（购买还没接入）。",
        ]
        if pending_parts:
            lines.append("待获取（艾琳想要、衣柜里还没有，不能当作已拥有或长期穿上）："
                         + "、".join(pending_parts) + "。")
        lines += [
            "规则：",
            "1. 只有旅人明确说“长期换上 / 以后都穿 / 换掉某件”才动长期基准，"
            '输出 [[CLOTH:{"type":"long_term_change","slot":"cloak","item":"墨绿连帽披风","action":"equip_long_term"}]]；'
            '长期换下用 {"type":"long_term_change","slot":"cloak","action":"unequip_long_term"}。',
            "2. “脱一下 / 暂时脱下 / 先别穿”只写临时状态，"
            '输出 [[CLOTH:{"type":"temporary_change","item":"棕色皮长靴","action":"remove","new_state":"off","location":"手中"}]]；'
            '临时穿上用 {"type":"temporary_change","item":"棕色皮长靴","action":"wear","new_state":"on"}。',
            "3. 已经脱下的衣物不要重复脱，直接说“已经脱下来了”。",
            "4. “待获取”只是艾琳想要、衣柜里还没有的衣物，不能写成已经拥有或长期穿上；"
            "旅人说已经拿到新衣时，提醒旅人打开“艾琳的衣柜”，在待获取清单点“已拿到入柜”，不要自己说已经入柜。",
            "5. 价格和扣款还没接入：不要报价格、不要说已经买到、不要说扣了多少金币。",
            "6. 标记每条单独一行，只能放在整条回复的最末尾（可以多条）；正文里不要解释、引用、展示或举例，"
            "写在正文中间或后面还有文字的都不算标记；没有衣物变化就不要输出。",
        ]
        return "\n".join(lines)

    # -------------------------------------------------------------- 事件校验
    def _log_event(self, entry):
        entry = dict(entry)
        entry.setdefault("at", _now())
        self._log.append(entry)
        limit = int(self._config.get("log_limit", 60) or 60)
        if len(self._log) > limit:
            self._log = self._log[-limit:]

    def recent_log(self, limit=8):
        return [dict(x) for x in self._log[-limit:]][::-1]

    def _touch_activity(self, state=None):
        """临时操作 = 活跃会话：清空空闲计时，并把 anchor 挪到当前位置。"""
        self._idle_minutes = 0.0
        self._rounds_since_event = 0
        anchor = self._anchor_from_state(state)
        if anchor is not None:
            self._anchor = anchor
        cur = self._game_minutes(state)
        if cur is not None:
            self._last_game_minutes = cur

    def apply_event(self, event, source="ai", state=None):
        """唯一的写入口：对话（source=ai）和界面按钮（source=ui）共用。"""
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动衣物。"}
        if not isinstance(event, dict):
            return {"ok": False, "status": "rejected", "message": "衣物事件格式不对，已忽略。"}
        snapshot = self._take_snapshot()
        kind = _clean_name(event.get("type"))
        if kind in ("temporary_change", "temp"):
            result = self._apply_temporary(event, state)
        elif kind in ("long_term_change", "long_term"):
            result = self._apply_long_term(event, state)
        else:
            result = {"ok": False, "status": "rejected", "message": "不认识的衣物事件类型，已忽略。"}
        self._log_event({
            "source": source, "type": kind or "?",
            "slot": result.get("slot"), "item": result.get("item"),
            "action": _clean_name(event.get("action")),
            "result": result.get("status", "ok"), "note": result.get("message", ""),
        })
        if result.get("ok") or result.get("status") == "pending":
            if not self.save():
                self._restore_snapshot(snapshot)
                failed = self._save_failed_result()
                failed["slot"] = result.get("slot")
                failed["item"] = result.get("item")
                return failed
        return result

    def _resolve_item_request(self, item_key, raw_slot, allow_unknown_with_slot=False):
        """把事件里的衣物和槽位对齐；返回 (slot, item, 错误说明)。

        衣柜里已有的衣物只能进它自己的 slots。只有「帽子」「黑帽」这种
        槽位称呼/当前称呼才可以在没写 slot 时推断槽位；写错 slot 就拒绝。
        """
        explicit = None
        if raw_slot not in (None, ""):
            if not isinstance(raw_slot, str) or raw_slot not in SLOT_NAMES:
                return None, None, f"衣柜没有“{_clean_name(raw_slot) or '这个'}”槽位。"
            explicit = raw_slot
        item = self.find_item(item_key) if item_key else None
        if item is not None:
            item_slots = [s for s in (item.get("slots") or []) if s in SLOT_NAMES]
            name = item.get("name") or item_key
            if not item_slots:
                return None, item, f"“{name}”没有有效的衣物槽位，先不动。"
            if explicit and explicit not in item_slots:
                owners = "、".join(_slot_label(s) for s in item_slots)
                return None, item, (f"“{name}”属于{owners}，不能放进"
                                    f"{_slot_label(explicit)}，先不动。")
            return explicit or item_slots[0], item, ""
        if item_key:
            alias_slot = self.slot_of_item_or_name(item_key)
            if alias_slot is None:
                if allow_unknown_with_slot and explicit:
                    return explicit, None, ""
                return None, None, (f"衣柜里没有“{item_key}”，不知道它属于哪一个槽位，"
                                    "先不动。")
            if explicit and explicit != alias_slot:
                return None, None, (f"“{item_key}”指的是{_slot_label(alias_slot)}，"
                                    f"不是{_slot_label(explicit)}，先不动。")
            return explicit or alias_slot, None, ""
        if explicit is None:
            return None, None, "没有说明是哪一件衣物，先不动。"
        return explicit, None, ""

    def _apply_temporary(self, event, state=None):
        action = _clean_name(event.get("action")).lower()
        item_key = _clean_name(event.get("item") or event.get("name"))
        remove_actions = ("remove", "off", "take_off", "unequip")
        wear_actions = ("wear", "on", "put_on", "pick_up", "equip")
        if action not in remove_actions + wear_actions:
            return {"ok": False, "status": "rejected",
                    "message": "临时事件只能 wear 或 remove。"}
        slot, item, error = self._resolve_item_request(item_key, event.get("slot"))
        if error:
            return {"ok": False, "status": "rejected", "message": error}
        eff = self.effective(slot)
        if action in remove_actions:
            if eff["state"] == "empty":
                return {"ok": False, "status": "rejected", "slot": slot, "item": None,
                        "message": f"{_slot_label(slot)}这边本来就没有穿东西。"}
            if item is not None and item.get("id") != eff.get("item"):
                return {"ok": False, "status": "rejected", "slot": slot,
                        "item": eff.get("item"),
                        "message": (f"{_slot_label(slot)}现在不是“{item.get('name') or item_key}”，"
                                    "先不动。")}
            item_id = eff.get("item")
            display = self.item_name(item_id) or _slot_label(slot)
            if eff["state"] == "off":
                return {"ok": False, "status": "rejected", "slot": slot, "item": item_id,
                        "message": f"{display}已经脱下来了。"}
            self._overrides[slot] = {"item": item_id, "name": display, "state": "off",
                                     "location": _clean_name(event.get("location")) or "手中"}
            self._touch_activity(state)
            return {"ok": True, "status": "ok", "slot": slot, "item": item_id,
                    "message": f"{display}已临时脱下（手中），长期衣柜不变。"}
        # 穿上的目标：衣柜里明确点名的衣物，或者这个槽位当前的长期基准。
        target_id = item["id"] if item is not None else self._baseline.get(slot)
        name = item["name"] if item is not None else self.item_name(target_id)
        if not target_id:
            return {"ok": False, "status": "rejected", "slot": slot, "item": None,
                    "message": f"{_slot_label(slot)}没有长期穿戴的衣物，也没有可以换上的名字。"}
        if eff["state"] == "on" and eff.get("item") == target_id:
            return {"ok": False, "status": "rejected", "slot": slot, "item": target_id,
                    "message": f"{name}本来就穿着。"}
        if target_id == self._baseline.get(slot):
            self._overrides.pop(slot, None)     # 穿回基准那件：临时覆盖直接消失
        else:
            self._overrides[slot] = {"item": target_id, "name": name, "state": "on",
                                     "location": ""}
        self._touch_activity(state)
        return {"ok": True, "status": "ok", "slot": slot, "item": target_id,
                "message": f"{name}已临时穿上，长期衣柜不变。"}

    def _apply_long_term(self, event, state=None):
        action = _clean_name(event.get("action")).lower()
        item_key = _clean_name(event.get("item") or event.get("name"))
        equip_actions = ("equip_long_term", "equip", "wear_long_term", "long_term")
        unequip_actions = ("unequip_long_term", "remove_long_term", "clear", "off_long_term")
        if action not in equip_actions + unequip_actions:
            return {"ok": False, "status": "rejected",
                    "message": "长期事件只能 equip_long_term 或 unequip_long_term。"}
        slot, item, error = self._resolve_item_request(
            item_key, event.get("slot"), allow_unknown_with_slot=(action in equip_actions))
        if error:
            return {"ok": False, "status": "rejected", "message": error}
        if action in equip_actions:
            if not item_key:
                return {"ok": False, "status": "rejected", "slot": slot,
                        "message": "长期换装要说明衣柜里的衣物名字，先不动。"}
            if item is None:
                self._pending.append({"slot": slot, "item": item_key, "at": _now()})
                self._settle_pending()
                return {"ok": False, "status": "pending", "slot": slot, "item": item_key,
                        "message": f"衣柜里还没有“{item_key}”，记为待获取，长期基准不变。"}
            prev = self._baseline.get(slot)
            self._baseline[slot] = item["id"]
            self._overrides.pop(slot, None)
            self._touch_activity(state)
            return {"ok": True, "status": "ok", "slot": slot, "item": item["id"],
                    "message": f"长期换装：{_slot_label(slot)}由{self.item_name(prev) or '空'}换成{item['name']}。"}
        prev = self._baseline.get(slot)
        self._baseline[slot] = None
        self._overrides.pop(slot, None)
        self._touch_activity(state)
        return {"ok": True, "status": "ok", "slot": slot, "item": None,
                "message": f"长期换下：{_slot_label(slot)}的{self.item_name(prev) or '衣物'}已收进衣柜。"}

    # ------------------------------------------------------------ 回退与计时
    @staticmethod
    def _game_minutes(state):
        """把 state 的日期+时钟换成游戏内分钟；读不到返回 None。"""
        if not isinstance(state, dict):
            return None
        date = str(state.get("date") or "")
        clock = str(state.get("clock") or "")
        d = re.findall(r"\d+", date)
        c = re.findall(r"\d+", clock)
        if len(d) >= 3 and len(c) >= 2:
            try:
                year, month, day = int(d[0]), int(d[1]), int(d[2])
                hour, minute = int(c[0]), int(c[1])
                second = int(c[2]) if len(c) >= 3 else 0
                # 游戏内只关心“过去了多久”，用固定 30 天的月份做线性刻度即可。
                days = (year * 12 + month) * 30 + day
                return days * 1440 + hour * 60 + minute + second / 60.0
            except (TypeError, ValueError):
                return None
        try:
            return float(state.get("turn"))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _anchor_from_state(state):
        if not isinstance(state, dict):
            return None
        pos = state.get("world_position") or []
        try:
            x, y = int(pos[0]), int(pos[1])
        except (TypeError, ValueError, IndexError):
            x = y = None
        anchor = {"area_id": state.get("area_id"), "map_level": state.get("map_level"),
                  "x": x, "y": y, "game_minutes": ClothingState._game_minutes(state)}
        if x is None and y is None and anchor["area_id"] is None:
            return None
        return anchor

    def _reset(self, reason, state=None):
        had = self.has_temporary()
        self._overrides = {}
        self._idle_minutes = 0.0
        self._rounds_since_event = 0
        anchor = self._anchor_from_state(state)
        if anchor is not None:
            self._anchor = anchor
        cur = self._game_minutes(state)
        if cur is not None:
            self._last_game_minutes = cur
        self._last_reset = reason
        if had:
            self._log_event({"source": "system", "type": "reset", "action": reason,
                             "result": "ok", "note": "临时状态回退到当前长期基准"})
        return {"reset": had, "reason": reason,
                "message": "艾琳衣物已恢复为当前长期基准穿戴。" if had else ""}

    def tick(self, state=None):
        """每帧状态回调：判游戏内空闲超时、跨场景、大幅移动。"""
        if not self.enabled:
            return {"reset": False, "reason": "", "message": ""}
        cur = self._game_minutes(state)
        if cur is not None and self._last_game_minutes is not None:
            delta = cur - self._last_game_minutes
            if delta > 0:
                # 游戏暂停/菜单/不操作时时钟不动，delta=0，天然不计时。
                cap = float(self._config.get("max_game_minutes_per_tick", 120) or 120)
                self._idle_minutes += min(delta, cap)
        if cur is not None:
            self._last_game_minutes = cur
        anchor = self._anchor_from_state(state)
        if anchor is None:
            return {"reset": False, "reason": "", "message": ""}
        if self._anchor is None:
            self._anchor = anchor
            return {"reset": False, "reason": "", "message": ""}
        if not self.has_temporary():
            # 没有临时状态时只跟着走，不报“重置”，免得每走一步都弹提示。
            self._anchor = anchor
            return {"reset": False, "reason": "", "message": ""}
        # 跨场景
        if self._config.get("reset_on_area_change", True):
            if (anchor.get("area_id") != self._anchor.get("area_id")
                    or anchor.get("map_level") != self._anchor.get("map_level")):
                return self._reset("跨场景（area / 地图层变化）", state)
        # 大幅移动
        try:
            ax, ay = self._anchor.get("x"), self._anchor.get("y")
            bx, by = anchor.get("x"), anchor.get("y")
            if None not in (ax, ay, bx, by):
                dist = max(abs(int(ax) - int(bx)), abs(int(ay) - int(by)))
                if dist > int(self._config.get("move_radius", 12) or 12):
                    return self._reset(f"大幅移动（{dist} 格）", state)
        except (TypeError, ValueError):
            pass
        # 游戏内空闲超时
        if self._idle_minutes >= float(self._config.get("idle_game_minutes", 10) or 10):
            return self._reset("游戏内空闲超时", state)
        return {"reset": False, "reason": "", "message": ""}

    def note_round(self, state=None):
        """每轮对话 +1；超过 N 轮没有衣物事件算话题中断。"""
        if not self.enabled:
            return {"reset": False, "reason": "", "message": ""}
        self._rounds_since_event += 1
        limit = int(self._config.get("topic_idle_turns", 8) or 8)
        if self.has_temporary() and self._rounds_since_event >= max(1, limit):
            return self._reset(f"话题中断（{self._rounds_since_event} 轮没有衣物变化）", state)
        return {"reset": False, "reason": "", "message": ""}

    def reset_now(self, state=None, reason="手动恢复"):
        if not self.enabled:
            return {"ok": False, "reset": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动衣物。"}
        return self._reset(reason, state)

    # ---------------------------------------------------------------- 衣柜写入
    def set_baseline(self, slot, item_key, source="ui", state=None):
        """界面「设为长期穿戴」：等价于一条 long_term_change。"""
        return self.apply_event({"type": "long_term_change", "slot": slot, "item": item_key,
                                 "action": "equip_long_term"}, source=source, state=state)

    def clear_baseline(self, slot, source="ui", state=None):
        """界面「长期换下」。"""
        return self.apply_event({"type": "long_term_change", "slot": slot,
                                 "action": "unequip_long_term"}, source=source, state=state)

    def temp_remove(self, slot, source="ui", state=None, location="手中"):
        eff = self.effective(slot)
        return self.apply_event({"type": "temporary_change", "slot": slot,
                                 "item": eff.get("item") or _slot_label(slot),
                                 "action": "remove", "new_state": "off",
                                 "location": location}, source=source, state=state)

    def temp_wear(self, slot, item_key=None, source="ui", state=None):
        return self.apply_event({"type": "temporary_change", "slot": slot,
                                 "item": item_key or self._baseline.get(slot),
                                 "action": "wear", "new_state": "on"},
                                source=source, state=state)

    def _make_wardrobe_item(self, name, slots, source, info=None, icon=None):
        """只造一个新的衣物条目；是否写盘由调用它的外层操作统一决定。"""
        base = "manual_" + str(int(time.time() * 1000))
        iid, n = base, 2
        while self.find_item(iid):
            iid = f"{base}_{n}"
            n += 1
        return {"id": iid, "name": name, "slots": list(slots), "source": source,
                "price": None, "icon": clothing_icons.normalize_icon_name(icon),
                "info": copy.deepcopy(info) if info is not None else empty_item_info()}

    def _write_icon_for_item(self, item_id, icon_source):
        """把导入图标写到项目图标目录；返回 (可回滚记录, 回执)。"""
        prep = clothing_icons.prepare_icon(icon_source, item_id, self.icon_dir)
        if not prep.get("ok"):
            return None, {"ok": False, "status": "icon_error",
                          "message": prep.get("message") or "图标没有导入。"}
        destination = clothing_icons.icon_path(prep["filename"], self.icon_dir)
        if destination is None:
            return None, {"ok": False, "status": "icon_error",
                          "message": "图标的内部名称不合法，未导入。"}
        old_bytes = None
        try:
            if destination.is_file():
                old_bytes = destination.read_bytes()
            destination.parent.mkdir(parents=True, exist_ok=True)
            temporary = destination.with_name(destination.name + ".tmp")
            temporary.write_bytes(prep["bytes"])
            temporary.replace(destination)
        except OSError:
            try:
                destination.with_name(destination.name + ".tmp").unlink()
            except OSError:
                pass
            return None, {"ok": False, "status": "icon_error",
                          "message": "图标保存失败，请检查素材目录是否可写。"}
        return (destination, old_bytes), {"ok": True, "icon": prep["filename"],
                                          "message": prep["message"]}

    @staticmethod
    def _rollback_icon_install(change):
        """保存衣物失败时把图标文件恢复到导入前，别留下半套改动。"""
        if not change:
            return
        destination, old_bytes = change
        try:
            if old_bytes is None:
                destination.unlink()
            else:
                destination.write_bytes(old_bytes)
        except OSError:
            pass

    def add_wardrobe_item(self, name, slots=None, source="手工加入", info=None, icon_source=None):
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动衣柜。"}
        name = _clean_name(name)
        if not name:
            return {"ok": False, "message": "衣物名字不能是空的。"}
        if len(name) > MAX_ITEM_NAME:
            return {"ok": False, "message": f"衣物名字最多 {MAX_ITEM_NAME} 个字，写短一点更好认。"}
        if self.find_item(name):
            return {"ok": False, "message": f"衣柜里已经有“{name}”了。"}
        slots = _clean_slots(slots)
        if not slots:
            return {"ok": False, "message": "请至少选择一个衣物类型，再放进衣柜。"}
        clean_info, info_error = clean_item_info(info if info is not None else {}, strict=True)
        if info_error:
            return {"ok": False, "message": info_error}
        item = self._make_wardrobe_item(name, slots, source, info=clean_info)
        icon_change = None
        if icon_source is not None:
            icon_change, icon_result = self._write_icon_for_item(item["id"], icon_source)
            if not icon_result.get("ok"):
                return icon_result
            item["icon"] = icon_result["icon"]
        snapshot = self._take_snapshot()
        self._wardrobe.append(item)
        cleared_pending = self._settle_pending()
        if not self.save():
            self._restore_snapshot(snapshot)
            self._rollback_icon_install(icon_change)
            return self._save_failed_result()
        msg = f"“{name}”已加入衣柜。"
        if cleared_pending:
            msg += "已从待获取清单移到衣柜：" + "、".join(dict.fromkeys(cleared_pending)) + "。"
        return {"ok": True, "item": copy.deepcopy(item), "cleared_pending": cleared_pending,
                "message": msg}

    def update_item_details(self, item_key, info=None, icon_source=None, clear_icon=False,
                            source="ui"):
        """只改已有衣物的文字资料/图标；不改名字、槽位、基准或临时状态。"""
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动衣物资料。"}
        item = self.find_item(item_key)
        if item is None:
            return {"ok": False, "status": "not_found", "message": "衣柜里找不到这件衣物。"}
        if icon_source is not None and clear_icon:
            return {"ok": False, "message": "不能同时导入新图标和移除旧图标，请选一种。"}
        if info is None:
            new_info, _ignored = clean_item_info(item.get("info"))
        else:
            new_info, info_error = clean_item_info(info, strict=True)
            if info_error:
                return {"ok": False, "message": info_error}
        item_id = item["id"]
        index = next(i for i, current in enumerate(self._wardrobe)
                     if current.get("id") == item_id)
        icon_change = None
        new_icon = item.get("icon")
        if icon_source is not None:
            icon_change, icon_result = self._write_icon_for_item(item_id, icon_source)
            if not icon_result.get("ok"):
                return icon_result
            new_icon = icon_result["icon"]
        elif clear_icon:
            new_icon = None
        snapshot = self._take_snapshot()
        self._wardrobe[index]["info"] = new_info
        self._wardrobe[index]["icon"] = new_icon
        note = f"更新了“{item['name']}”的衣物资料。"
        if icon_change:
            note = f"更新了“{item['name']}”的衣物资料并导入了图标。"
        elif clear_icon:
            note = f"移除了“{item['name']}”的图标。"
        self._log_event({"source": source, "type": "wardrobe_details", "item": item_id,
                         "action": "update", "result": "ok", "note": note})
        if not self.save():
            self._restore_snapshot(snapshot)
            self._rollback_icon_install(icon_change)
            return self._save_failed_result()
        updated = copy.deepcopy(self._wardrobe[index])
        msg = f"“{item['name']}”的资料已保存。"
        if icon_change:
            msg = f"“{item['name']}”的资料和图标已保存。"
        elif clear_icon:
            msg = f"“{item['name']}”的资料已保存，图标已移除。"
        return {"ok": True, "status": "ok", "item": updated, "message": msg}

    def remove_pending(self, slot, item, source="ui"):
        """只从待获取清单删掉一条；不动衣柜、基准或临时状态。"""
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动待获取清单。"}
        slot = _clean_name(slot)
        item = _clean_name(item)
        if slot not in SLOT_NAMES or not item:
            return {"ok": False, "status": "rejected",
                    "message": "待获取条目的槽位或名字不对，已忽略。"}
        snapshot = self._take_snapshot()
        self._settle_pending()
        key = (slot, _normalise_name(item))
        index = next((i for i, p in enumerate(self._pending)
                      if (p.get("slot"), _normalise_name(p.get("item"))) == key), None)
        if index is None:
            return {"ok": False, "status": "not_found",
                    "message": "待获取清单里没有这一条，可能已经入柜或移除。"}
        removed = self._pending.pop(index)
        self._log_event({"source": source, "type": "pending_remove",
                         "slot": slot, "item": removed["item"], "action": "remove",
                         "result": "ok", "note": f"已移除待获取：{_slot_label(slot)} {removed['item']}。"})
        if not self.save():
            self._restore_snapshot(snapshot)
            failed = self._save_failed_result()
            failed["slot"] = slot
            failed["item"] = removed["item"]
            return failed
        return {"ok": True, "status": "ok", "slot": slot, "item": removed["item"],
                "message": f"已移除待获取：{_slot_label(slot)} {removed['item']}。"}

    def clear_pending(self, source="ui"):
        """整批清空待获取清单；仍是一次原子保存，不动衣柜和穿戴。"""
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动待获取清单。"}
        snapshot = self._take_snapshot()
        self._settle_pending()
        removed = [dict(p) for p in self._pending]
        if not removed:
            return {"ok": False, "status": "not_found", "message": "待获取清单已经是空的。"}
        self._pending = []
        self._log_event({"source": source, "type": "pending_clear", "action": "clear",
                         "result": "ok", "note": f"已移除 {len(removed)} 条待获取。"})
        if not self.save():
            self._restore_snapshot(snapshot)
            return self._save_failed_result()
        return {"ok": True, "status": "ok", "removed": removed,
                "message": f"已移除全部 {len(removed)} 条待获取；衣柜和穿戴没有变。"}

    # -------------------------------------------------------- 购买（占位接口）
    def get_item_price(self, item):
        """占位：后续按游戏物价生成模糊价；现在一律 not_implemented。"""
        return {"status": "not_implemented", "item": _clean_name(item),
                "hint": "购买还没接入；价格表要等物价来源接上再生成。"}

    def purchase_item(self, item):
        """占位：未接入时不扣钱、不入柜，绝不编价格。"""
        return {"status": "not_implemented", "item": _clean_name(item),
                "message": "购买新衣还没接入：现在不会扣金币，也不会把衣服加进衣柜。",
                "price": None}

    # ------------------------------------------------------------ 初始穿戴草稿
    def draft_rows(self):
        """把草稿整理成界面能直接显示的行。"""
        rows = []
        slots = (self._draft or {}).get("slots") if isinstance(self._draft, dict) else None
        if not isinstance(slots, dict):
            return rows
        for slot in SLOT_ORDER:
            cell = slots.get(slot)
            if cell is None:
                continue
            if isinstance(cell, str):
                cell = {"item": cell}
            if not isinstance(cell, dict):
                continue
            rows.append({"slot": slot, "label": _slot_label(slot),
                         "item": _clean_name(cell.get("item")),
                         "confidence": _clean_name(cell.get("confidence")) or "unknown",
                         "note": _clean_name(cell.get("note"))})
        return rows

    def set_draft(self, draft, source="识别草稿"):
        if not isinstance(draft, dict):
            draft = {}
        snapshot = self._take_snapshot()
        self._draft = {"created_at": _now(), "source": source, "slots": draft.get("slots") or {}}
        if not self.save():
            self._restore_snapshot(snapshot)
            return self._save_failed_result()
        return {"ok": True, "status": "ok", "message": "穿戴草稿已保存。", "draft": self._draft}

    def confirm_draft(self, rows=None, source="ui", state=None):
        """把草稿（可人工改过）写进 baseline；unknown 的不写，绝不编。"""
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有改动衣物。"}
        snapshot = self._take_snapshot()
        rows = rows if rows is not None else self.draft_rows()
        written, skipped = [], []
        for row in rows:
            item_name = _clean_name(row.get("item"))
            slot = row.get("slot")
            if slot not in SLOT_NAMES:
                continue
            if not item_name or _clean_name(row.get("confidence")).lower() == "unknown":
                skipped.append(_slot_label(slot))
                continue
            item = self.find_item(item_name)
            if item is None:
                # 草稿确认是整批一次落盘：中途失败会由外层恢复整个快照，不留半成品。
                item = self._make_wardrobe_item(item_name, [slot], "识别确认")
                self._wardrobe.append(item)
            if item is None:
                skipped.append(_slot_label(slot))
                continue
            self._baseline[slot] = item["id"]
            self._overrides.pop(slot, None)
            written.append(f"{_slot_label(slot)}={item['name']}")
        cleared_pending = self._settle_pending()
        if written:
            self._touch_activity(state)
            self._log_event({"source": source, "type": "baseline_confirm",
                             "result": "ok", "note": "、".join(written)})
        self._draft = {}
        if not self.save():
            self._restore_snapshot(snapshot)
            failed = self._save_failed_result()
            failed["written"] = []
            failed["skipped"] = skipped
            failed["cleared_pending"] = []
            return failed
        msg = "已写入长期基准：" + ("、".join(written) if written else "无")
        if skipped:
            msg += "；未确认（不猜）的槽位：" + "、".join(skipped)
        if cleared_pending:
            msg += "；已从待获取清单移入衣柜：" + "、".join(dict.fromkeys(cleared_pending))
        return {"ok": bool(written), "message": msg, "written": written, "skipped": skipped,
                "cleared_pending": cleared_pending}

    def recognize_draft(self, image_path=None, config=None):
        """用当前视觉模型读人物图，产出草稿（只当草稿，不写基准）。"""
        if not self.enabled:
            return {"ok": False, "status": "disabled",
                    "message": "衣物功能已关闭（enabled=false），本次没有调用看图模型。"}
        import ai_backend
        import ai_config

        path = Path(image_path) if image_path else CHARACTER_IMAGE
        if not path.is_file():
            return {"ok": False, "message": f"找不到艾琳人物图：{path}"}
        cfg = config if isinstance(config, dict) else ai_config.load_config()
        try:
            b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        except OSError as exc:
            return {"ok": False, "message": f"人物图读不出来：{exc}"}
        schema = ('{"slots":{"hat":{"item":null,"confidence":"unknown"},'
                  '"top":{"item":null,"confidence":"unknown"},"outer":{"item":null,"confidence":"unknown"},'
                  '"cloak":{"item":null,"confidence":"unknown"},"bottom":{"item":null,"confidence":"unknown"},'
                  '"underwear":{"item":null,"confidence":"unknown"},"panties":{"item":null,"confidence":"unknown"},'
                  '"socks":{"item":null,"confidence":"unknown"},"shoes":{"item":null,"confidence":"unknown"},'
                  '"accessory":{"item":null,"confidence":"unknown"}}}')
        messages = [
            {"role": "system", "content": (
                "你在帮一个游戏同伴整理穿戴清单。只看图里能确认的衣物："
                "帽子、上装、外套、披风、下装、内衣、内裤、袜子、鞋、饰品十个槽位。"
                "看不清或图里没有的槽位，item 写 null、confidence 写 unknown，绝对不要编造。"
                "名字要短而具体，不写颜色以外的属性，也不要写数值。"
                "只输出一个 JSON 对象，不要解释、不要 markdown。格式：" + schema)},
            {"role": "user", "content": "这是艾琳的人物图，请给出她的穿戴草稿 JSON。"},
        ]
        try:
            res = ai_backend.ask(messages, cfg, images=[b64])
        except Exception as exc:                       # 视觉模型不可用等
            return {"ok": False, "message": f"看图模型没有成功：{exc}"}
        if not res.get("ok"):
            return {"ok": False, "message": res.get("error_label") or "看图模型这次没有返回结果。"}
        text = str(res.get("answer") or "")
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return {"ok": False, "message": "模型没有给出 JSON 草稿，可以手动填。"}
        try:
            draft = json.loads(match.group(0))
        except ValueError:
            return {"ok": False, "message": "模型给的 JSON 不完整，可以手动填。"}
        slots = draft.get("slots") if isinstance(draft, dict) else None
        if not isinstance(slots, dict):
            return {"ok": False, "message": "草稿格式不对，可以手动填。"}
        clean = {}
        for slot in SLOT_ORDER:
            cell = slots.get(slot)
            if not isinstance(cell, dict):
                continue
            item = _clean_name(cell.get("item"))
            conf = _clean_name(cell.get("confidence")).lower() or "unknown"
            if not item:
                clean[slot] = {"item": "", "confidence": "unknown"}
            else:
                clean[slot] = {"item": item, "confidence": conf}
        draft_result = self.set_draft({"slots": clean}, source=path.name)
        if not draft_result.get("ok"):
            return draft_result
        return {"ok": True, "message": f"草稿已生成（{len(clean)} 个槽位），确认后才会写进基准。",
                "draft": clean}


# ------------------------------------------------------------ 回复标记解析
def _marker_end(raw, start):
    """返回 (从 start 开始的 CLOTH 标记应清理到的位置, 是否有完整外层结束)。

    按字符串、花括号与方括号层级寻找最外层 ``]]``，所以 JSON 字符串值里
    含有 ``]]`` 也不会把标记截成两半。结构坏了或没有闭合时返回全文末尾，
    并标记为未闭合；调用方只对位于回复末尾的坏标记做整段清理。
    """
    content = start + len(MARKER_OPEN)
    n = len(raw)
    stack = []
    quote = None
    i = content
    while i < n:
        ch = raw[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch == "]" and not stack and raw.startswith("]]", i):
            return i + 2, True
        if ch in "[{":
            stack.append(ch)
        elif ch == "]" and stack and stack[-1] == "[":
            stack.pop()
        elif ch == "}" and stack and stack[-1] == "{":
            stack.pop()
        i += 1
    return n, False


def _pop_trailing_cloth(text):
    """拆掉末尾一条独占一行的 CLOTH 标记；不是末尾标记时返回 None。

    返回 (剩余正文, 标记内文, 是否有完整外层结束)。未闭合或在末尾的坏结构
    也返回剩余正文，交给 parse_reply 作为坏标记丢弃，不把原始片段露给用户。
    """
    trimmed = text.rstrip(" \t\r\n")
    if not trimmed:
        return None
    start = trimmed.rfind(MARKER_OPEN)
    if start < 0:
        return None
    line_start = trimmed.rfind("\n", 0, start) + 1
    # 必须独立成行：行内前面只能有空白，不能把“正文里举例的标记”当指令。
    if trimmed[line_start:start].strip():
        return None
    end, closed = _marker_end(trimmed, start)
    if closed:
        # 只允许闭合后还剩空白或模型多写的右方括号，出现其它文字就不是末尾标记。
        if trimmed[end:].strip("] \t\r\n"):
            return None
        inner = trimmed[start + len(MARKER_OPEN):end - 2]
        return trimmed[:start].rstrip(), inner, True
    return trimmed[:start].rstrip(), "", False


def strip_marker_spans(raw):
    """兜底清洗：删掉形似衣物标记的片段（含没闭合的），不动其它正文。

    只在异常兜底时用来防止原始标记泄露，不是判断指令的入口；正常解析只认
    parse_reply 的末尾标记规则，正文里提到的 CLOTH 字样会原样保留。
    """
    if not isinstance(raw, str):
        return ""
    parts = []
    last = 0
    search_from = 0
    while True:
        start = raw.find(MARKER_OPEN, search_from)
        if start < 0:
            break
        end, _closed = _marker_end(raw, start)
        end = max(end, start + len(MARKER_OPEN))
        parts.append(raw[last:start])
        last = end
        search_from = end
    parts.append(raw[last:])
    return "".join(parts)


def parse_reply(raw, max_events=MAX_EVENTS_PER_REPLY):
    """只把回复最末尾、每条独占一行的 [[CLOTH:{...}]] 当指令。

    返回 (干净正文, 合法事件列表)。末尾可连续有多条 CLOTH 标记，按原顺序
    最多返回 max_events 个 JSON 对象；坏 JSON、非对象、超量标记只清掉不执行。
    标记必须完整位于整条回复的末尾；正文中间提到或举例的 [[CLOTH:…]]、
    以及标记后还有文字的，都按普通正文保留。末尾的坏标记整段清掉（含未闭合
    或字符串结构坏掉的情况），不留下 ``]]`` 或 JSON 碎片。
    """
    if not isinstance(raw, str):
        return "", []
    inners = []
    text = raw
    while True:
        popped = _pop_trailing_cloth(text)
        if popped is None:
            break
        text, inner, closed = popped
        if closed:
            inners.append(inner)
    events = []
    # inners 是从下往上收集的；事件必须按回复中出现的先后执行。
    for inner in reversed(inners):
        if len(events) >= max_events:
            break
        try:
            obj = json.loads(inner)
        except (ValueError, TypeError):
            continue
        if isinstance(obj, dict):
            events.append(obj)
    return text.strip(), events


__all__ = ["ClothingState", "SLOTS", "SLOT_NAMES", "SLOT_ORDER", "STATE_FILE",
           "MARKER_OPEN", "parse_reply", "strip_marker_spans", "DEFAULT_CONFIG",
           "_coerce_bool"]
