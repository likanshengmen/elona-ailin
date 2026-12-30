#!/usr/bin/env python
"""ElonaPlus 2.30 live state reader (read-only).

Reads the game process memory directly (no screenshots):
  * locates the live cdata / adata / gdata integer arrays by scanning for
    signatures taken from the on-disk save (which the game rewrites on load)
  * maps player fields using the ElonaPlus source definitions
    (defines/mod.hsp in the public 2.05 Custom-GX reference source)
  * prints a compact JSON state summary

Usage:
  python elona_state.py                # print state JSON
  python elona_state.py --out state.json
  python elona_state.py --verbose      # include scan diagnostics
"""
import array, ctypes, gzip, json, os, sys, time, collections
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
GAME_DIR = os.path.dirname(os.path.dirname(HERE))  # AI军师/程序 -> elonaplus2.30
SAVE_DIR = os.path.join(GAME_DIR, "save", "sav_yang")
PID_FILE = os.path.join(HERE, "game_pid.txt")

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
k32.ReadProcessMemory.restype = wintypes.BOOL
k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.CloseHandle.argtypes = [wintypes.HANDLE]


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD), ("PartitionId", wintypes.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD)]


PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01

# field indices from research/src/2.05-custom-gx/defines/mod.hsp (CDATA_*)
CDATA_FIELDS = [
    ("x", 1), ("y", 2), ("x_new", 3), ("y_new", 4), ("sync", 6), ("pic", 7), ("sex", 8), ("interest", 14),
    ("height", 19), ("weight", 20), ("age", 21), ("turn_seen", 26), ("id", 27),
    ("gold", 30), ("platinum", 31), ("fame", 34), ("exp", 35), ("exp_to_next", 36),
    ("level", 38), ("speed_fix", 39), ("speed", 11), ("alignment", 40), ("skill_points", 41),
    ("inventory_weight", 43), ("carry_limit", 44), ("burden_state", 45), ("karma", 49),
    ("hp", 50), ("max_hp", 51), ("sp", 52), ("max_sp", 53), ("mp", 55), ("max_mp", 56),
    ("god", 61), ("piety", 62), ("pv", 70), ("dv", 71), ("attack", 72), ("damage", 73),
    ("area", 80), ("area_level", 81), ("direction", 83), ("curse", 87),
]
CONDITION_FIELDS = [(250, "poison"), (251, "sleep"), (252, "paralyze"), (253, "blind"),
                    (254, "confuse"), (255, "fear"), (256, "dim"), (257, "drunk"),
                    (258, "bleed"), (259, "wet"), (260, "insane"), (261, "sick"),
                    (262, "gravity")]
GDATA_FIELDS = [("turn", 4), ("world_x", 5), ("world_y", 6), ("year", 10), ("month", 11),
                ("day", 12), ("hour", 13), ("minute", 14), ("second", 15), ("weather", 17),
                ("area", 20), ("sub_area", 21), ("map_level", 22), ("sub_level", 23),
                ("home_level", 24), ("version", 96)]
ADATA_FIELDS = [("type", 0), ("x", 1), ("y", 2), ("start_on", 3), ("initialized", 7),
                ("time_scale", 9), ("max_level", 10), ("can_save", 11), ("id", 16),
                ("min_level", 17), ("last_visit", 19), ("boss", 20), ("random_seed", 24)]
# 城镇/据点代号 → 游戏内中文名（北提里斯 + 南提里斯城镇 + 避难所）。
# 代号取自 data/talk.txt 的 %AREA,<id>,JP 段（如 15/Palmia、55/Melugas、57/Ludus）；
# 中文写法参照本局汉化文本与 Elona 中文 wiki 的地理/城镇条目，避免把内部代号
# 当作“地城一层”去猜。未列出的野外/地城仍保留 area#<id>，由 prompt 明确说不知道。
AREA_NAMES = {
    5: "韦尔尼斯",
    11: "卡普尔港",
    12: "约恩村",
    14: "特尔斐",
    15: "帕罗米亚",
    30: "避难所",
    33: "诺耶尔",
    36: "鲁米艾斯特",
    50: "埃雷鲁",
    51: "鲁奥萨",
    52: "梅尔卡恩",
    53: "克莱阿尔玛",
    54: "瓦卢姆",
    55: "梅洛卡斯",
    56: "阿克·贝尔库",
    57: "路多斯",
}


class GameMemory:
    def __init__(self, pid):
        self.pid = pid
        self.h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not self.h:
            raise OSError(ctypes.get_last_error(), "OpenProcess failed (same-privilege/elevation?)")
        self.nregions = 0
        self.total_read = 0

    def close(self):
        if self.h:
            k32.CloseHandle(self.h); self.h = None

    def regions(self):
        addr = 0
        while addr < 0x100000000:
            mbi = MBI()
            r = k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi))
            if not r:
                break
            base = mbi.BaseAddress or 0
            size = mbi.RegionSize
            yield base, size, mbi.State, mbi.Protect, mbi.Type
            nxt = base + size
            if nxt <= addr:
                break
            addr = nxt

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        ok = k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got))
        if not ok or got.value != size:
            return None
        return buf.raw

    def iter_readable(self):
        for base, size, state, prot, typ in self.regions():
            if state != MEM_COMMIT or (prot & PAGE_GUARD) or (prot & 0xFF) in (0, PAGE_NOACCESS):
                continue
            if size > 200 * 1024 * 1024:
                continue
            data = self.read(base, size)
            if data is None:
                continue
            self.nregions += 1; self.total_read += size
            yield base, data


def load_save_ints(name, save_dir=None):
    path = os.path.join(save_dir or SAVE_DIR, name + ".s1")
    raw = gzip.decompress(open(path, "rb").read())
    a = array.array("i"); a.frombytes(raw)
    return a


def choose_anchors(ints, length, offsets, window=16):
    """Return [(offset, bytes)] anchors; skip all-zero / very low-entropy windows."""
    anchors = []
    for off in offsets:
        if off + window > length:
            continue
        w = ints[off:off + window]
        if sum(1 for x in w if x != 0) < 6 or len(set(w)) < 4:
            continue
        anchors.append((off, w.tobytes()))
    return anchors


def scan(mem, arrays):
    """arrays: {name: array('i')} -> {name: [(base, matched_anchor_count)]}"""
    anchors = {}
    for name, a in arrays.items():
        if name == "cdata":
            offs = [0, 8, 16, 24, 32, 48, 64, 96, 128, 160, 192, 224, 256, 320, 300, 500, 10000, 20000, 28000]
        elif name == "adata":
            offs = [0, 16, 32, 64, 96, 128, 256, 512, 1024, 2048, 4096, 6000, 8000, 12000, 16000]
        else:  # gdata: use several 16-int windows; elapsed play time changes a couple of fields
            offs = [0, 2, 4, 6, 8, 10, 12, 16, 20, 24, 28, 30, 36, 40, 50, 60, 70, 80, 90, 96, 98]
        anchors[name] = choose_anchors(a, len(a), offs, window=16)
    counters = {name: collections.Counter() for name in arrays}
    all_anchors = []
    for name, lst in anchors.items():
        for off, sig in lst:
            all_anchors.append((name, off, sig))
    for base, data in mem.iter_readable():
        for name, off, sig in all_anchors:
            p = data.find(sig)
            while p != -1:
                cand = base + p - off * 4
                if 0 < cand < 0x100000000:
                    counters[name][cand] += 1
                p = data.find(sig, p + 1)
    out = {}
    for name, c in counters.items():
        total = len(anchors[name])
        ranked = [(base, n) for base, n in c.most_common(8)]
        out[name] = (ranked, total)
    return out, {name: len(v) for name, v in anchors.items()}


def locate(mem, arrays):
    out, total_anchors = scan(mem, arrays)
    bases = {}
    diag = {}
    for name, (ranked, total) in out.items():
        best = None
        for base, n in ranked:
            raw = mem.read(base, len(arrays[name]) * 4)
            if raw is None:
                continue
            live = array.array("i"); live.frombytes(raw)
            diff = sum(1 for i in range(len(live)) if live[i] != arrays[name][i])
            if diff < 500:  # accept a plausible live copy
                best = (base, n, diff)
                break
        diag[name] = {"anchors": total, "top": ranked[:3], "chosen": best}
        if best:
            bases[name] = best[0]
    return bases, diag


def main():
    args = sys.argv[1:]
    verbose = "--verbose" in args
    outfile = os.path.join(HERE, "state_live.json")
    if "--out" in args:
        outfile = os.path.abspath(args[args.index("--out") + 1])
    pid = int(open(PID_FILE).read().strip())
    t0 = time.time()
    arrays = {n: load_save_ints(n) for n in ("cdata", "adata", "gdata")}
    mem = GameMemory(pid)
    try:
        bases, diag = locate(mem, arrays)
        raw = {}
        for name, base in bases.items():
            r = mem.read(base, len(arrays[name]) * 4)
            if r is not None:
                raw[name] = array.array("i"); raw[name].frombytes(r)
        missing = [n for n in arrays if n not in raw]
        if "cdata" not in raw or "gdata" not in raw:
            print(json.dumps({"error": "could not locate live arrays", "diag": diag,
                              "bases": {k: hex(v) for k, v in bases.items()}}, ensure_ascii=False, indent=1))
            sys.exit(2)
        c = raw["cdata"]; g = raw["gdata"]
        player = {k: c[i] for k, i in CDATA_FIELDS}
        conditions = {n: c[i] for i, n in CONDITION_FIELDS if c[i] != 0}
        gd = {k: g[i] for k, i in GDATA_FIELDS}
        state = {
            "read_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "game_pid": pid,
            "date": f"{gd['year']}/{gd['month']}/{gd['day']}",
            "clock": f"{gd['hour']:02d}:{gd['minute']:02d}:{gd['second']:02d}",
            "turn": gd["turn"],
            "world_position": [gd["world_x"], gd["world_y"]],
            "area_id": gd["area"],
            "area_name": AREA_NAMES.get(gd["area"], f"area#{gd['area']}"),
            "map_level": gd["map_level"],
            "weather_id": gd["weather"],
            "player": player,
            "conditions": conditions,
            "sanity": c[86] if len(c) > 86 else None,
            "debug": {
                "bases": {k: hex(v) for k, v in bases.items()},
                "diag": diag,
                "arrays_found": sorted(raw),
                "missing": missing,
                "regions_read": mem.nregions,
                "mb_read": round(mem.total_read / 1e6, 1),
                "scan_seconds": round(time.time() - t0, 2),
            },
        }
        txt = json.dumps(state, ensure_ascii=False, indent=1)
        with open(outfile, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
        print(txt if verbose else json.dumps({k: v for k, v in state.items() if k != "debug"}, ensure_ascii=False, indent=1))
        if verbose:
            print("saved", outfile)
    finally:
        mem.close()


if __name__ == "__main__":
    main()
