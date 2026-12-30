# -*- coding: utf-8 -*-
"""艾琳数据的本地备份 / 校验 / 恢复（标准库实现，无网络）。

只备份 AI 军师自己的配置、按存档隔离的记忆/性格/短期心情/向量缓存，
以及 save\\<存档槽>\\艾琳*.json 镜像。不改游戏原生 .s1 存档。

命令行：
    python.exe backup_manager.py create [--label 名字]
    python.exe backup_manager.py list
    python.exe backup_manager.py verify [zip]
    python.exe backup_manager.py restore [zip] --yes
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from pathlib import PurePosixPath


FORMAT = "elona-ai-backup"
VERSION = 1


def default_game_dir():
    return Path(__file__).resolve().parent.parent.parent


def backup_dir(game_dir=None):
    g = Path(game_dir) if game_dir else default_game_dir()
    return g / "AI军师" / "备份"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _collect(game_dir: Path):
    """返回 [(相对路径 posix 字符串, Path)]，路径均相对 game_dir。"""
    ai = game_dir / "AI军师"
    out = {}

    def add(p: Path):
        if not p.is_file():
            return
        try:
            rel = p.relative_to(game_dir).as_posix()
        except ValueError:
            return
        out[rel] = p

    cfg = ai / "配置"
    if cfg.exists():
        for p in sorted(cfg.iterdir()):
            if p.is_file():
                add(p)

    memroot = ai / "数据" / "记忆"
    if memroot.exists():
        for p in sorted(memroot.rglob("*")):
            if p.is_file() and p.suffix.lower() != ".tmp":
                add(p)

    save = game_dir / "save"
    if save.exists():
        for slot in sorted(save.iterdir()):
            if slot.is_dir():
                for p in sorted(slot.glob("艾琳*.json")):
                    add(p)
    return [(rel, out[rel]) for rel in sorted(out)]


def _clean_label(label):
    s = re.sub(r"[^\w\u4e00-\u9fff.\-]+", "_", str(label or "手动")).strip("._-")
    return s[:24] or "手动"


def create_backup(game_dir=None, label="手动"):
    """创建一份 zip + manifest，返回 manifest 字典（含 archive 路径）。"""
    g = (Path(game_dir) if game_dir else default_game_dir()).resolve()
    ai_dir = g / "AI军师"
    if not ai_dir.exists():
        raise FileNotFoundError(f"找不到 AI军师 目录：{ai_dir}")
    files = _collect(g)
    if not files:
        raise ValueError("没有可备份的艾琳配置文件/记忆/镜像。")
    out_dir = backup_dir(g)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"艾琳备份_{stamp}_{_clean_label(label)}"
    final = out_dir / (base + ".zip")
    n = 2
    while final.exists():
        final = out_dir / f"{base}_{n}.zip"
        n += 1
    entries = []
    payloads = []
    for rel, p in files:
        try:
            data = p.read_bytes()
        except OSError as e:
            raise OSError(f"读取 {p} 失败：{e}")
        payloads.append((rel, data))
        entries.append({"path": rel, "size": len(data), "sha256": _sha(data)})
    manifest = {
        "format": FORMAT, "version": VERSION,
        "created_at": _dt.datetime.now().isoformat(timespec="seconds"),
        "label": str(label or "手动"), "source_game_dir": str(g),
        "file_count": len(entries), "files": entries,
        "note": "仅艾琳的配置/记忆/性格/短期心情/向量缓存及 save 侧艾琳镜像；不含游戏本体存档。",
    }
    tmp = final.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for rel, data in payloads:
                z.writestr(rel, data)
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        os.replace(tmp, final)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
    m = dict(manifest)
    m["archive"] = str(final)
    return m


def read_manifest(zip_path):
    with zipfile.ZipFile(zip_path, "r") as z:
        raw = z.read("manifest.json")
    m = json.loads(raw.decode("utf-8"))
    if m.get("format") != FORMAT:
        raise ValueError("不是艾琳备份文件（manifest.format 不匹配）")
    if not isinstance(m.get("files"), list):
        raise ValueError("manifest.files 缺失或格式不对")
    return m


def list_backups(game_dir=None):
    d = backup_dir(game_dir)
    out = []
    if d.exists():
        for p in sorted(d.glob("艾琳备份_*.zip")):
            try:
                m = read_manifest(p)
                out.append({"archive": str(p), "name": p.name, "created_at": m.get("created_at"),
                            "label": m.get("label"), "file_count": m.get("file_count"),
                            "size": p.stat().st_size})
            except Exception as e:
                out.append({"archive": str(p), "name": p.name, "error": str(e)})
    return out


def _valid_backup_path(name):
    """只接受本模块会生成的三类艾琳数据路径，拒绝任意文件落盘。"""
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        return False
    try:
        parts = PurePosixPath(name).parts
    except ValueError:
        return False
    if not parts or ".." in parts or "." in parts:
        return False
    if len(parts) == 3 and parts[:2] == ("AI军师", "配置"):
        return True
    if len(parts) >= 4 and parts[:3] == ("AI军师", "数据", "记忆"):
        return not parts[-1].lower().endswith(".tmp")
    return (len(parts) == 3 and parts[0] == "save"
            and parts[2].startswith("艾琳") and parts[2].lower().endswith(".json"))


def verify_backup(zip_path):
    """逐文件 SHA-256 校验；返回 {ok, errors, ...}，不抛校验异常。"""
    errors = []
    try:
        with zipfile.ZipFile(zip_path, "r") as z:
            names = set(z.namelist())
            if "manifest.json" not in names:
                return {"ok": False, "errors": ["缺少 manifest.json"], "file_count": 0}
            m = json.loads(z.read("manifest.json").decode("utf-8"))
            if m.get("format") != FORMAT:
                errors.append("format != elona-ai-backup")
            files = m.get("files")
            if not isinstance(files, list):
                return {"ok": False, "errors": ["manifest.files 不是列表"]}
            archive_names = z.namelist()
            if len(archive_names) != len(set(archive_names)):
                errors.append("压缩包含重名条目")
            seen = set()
            for f in files:
                if not isinstance(f, dict):
                    errors.append("manifest.files 含无效条目")
                    continue
                rel = str(f.get("path") or "")
                if rel in seen:
                    errors.append(f"manifest.files 含重复路径：{rel}")
                    continue
                seen.add(rel)
                if not _valid_backup_path(rel):
                    errors.append(f"备份路径不在允许范围：{rel}")
                if not rel or rel not in names:
                    errors.append(f"缺失：{rel}")
                    continue
                data = z.read(rel)
                if len(data) != f.get("size"):
                    errors.append(f"大小不符：{rel}")
                if _sha(data) != f.get("sha256"):
                    errors.append(f"SHA-256 不符：{rel}")
            extra = sorted(n for n in names if n != "manifest.json" and
                           n not in {str(f.get("path")) for f in files})
            if extra:
                errors.append("包含清单外条目：" + "；".join(extra))
            return {"ok": not errors, "errors": errors, "file_count": len(files),
                    "extra": extra, "created_at": m.get("created_at")}
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        return {"ok": False, "errors": [str(e)], "file_count": 0}


def _pick_zip(game_dir, which):
    if which:
        p = Path(which)
        if p.exists():
            return p
        cand = backup_dir(game_dir) / str(which)
        if cand.exists():
            return cand
        raise FileNotFoundError(str(which))
    items = sorted(backup_dir(game_dir).glob("艾琳备份_*.zip"),
                   key=lambda p: p.stat().st_mtime)
    if not items:
        raise FileNotFoundError("还没有备份。先运行 create。")
    return items[-1]


def restore_backup(zip_path, game_dir=None, make_safety=True):
    """校验通过后覆盖恢复属于艾琳的文件；恢复前默认再做一份安全备份。"""
    g = (Path(game_dir) if game_dir else default_game_dir()).resolve()
    zp = Path(zip_path)
    v = verify_backup(zp)
    if not v.get("ok"):
        raise ValueError("备份校验失败，拒绝恢复：" + "；".join(v.get("errors") or []))
    safety = None
    if make_safety:
        try:
            safety = create_backup(g, label="恢复前自动备份")["archive"]
        except Exception as e:
            # 没做成安全备份就不动任何现有文件；不能把未知的回滚风险留给用户。
            raise RuntimeError("恢复前自动备份失败，已取消恢复，原文件未改动：" + str(e)) from e

    out_dir = backup_dir(g)
    out_dir.mkdir(parents=True, exist_ok=True)
    restored = 0
    with tempfile.TemporaryDirectory(prefix=".elona_ai_restore_", dir=out_dir) as td:
        with zipfile.ZipFile(zp, "r") as z:
            manifest = read_manifest(zp)
            names = [str(f.get("path") or "") for f in manifest["files"]]
            if set(names) != set(z.namelist()) - {"manifest.json"}:
                raise ValueError("备份内容与清单不一致，拒绝恢复。")
            staging = []
            for name in names:
                if not _valid_backup_path(name):
                    raise ValueError("备份内含不在允许范围的路径：" + name)
                dest = (g / Path(*PurePosixPath(name).parts)).resolve()
                if not str(dest).lower().startswith(str(g).lower() + os.sep):
                    raise ValueError("备份路径越界：" + name)
                q = Path(td) / Path(*PurePosixPath(name).parts)
                q.parent.mkdir(parents=True, exist_ok=True)
                q.write_bytes(z.read(name))
                staging.append((q, dest))
        # 先把整个包读入暂存区；读取/校验失败时还没碰任何目标文件。
        # 提交阶段若某次替换失败，按逆序还原已替换文件，避免半恢复。
        changed = []
        try:
            for q, dest in staging:
                dest.parent.mkdir(parents=True, exist_ok=True)
                old = dest.read_bytes() if dest.is_file() else None
                os.replace(q, dest)
                changed.append((dest, old))
                restored += 1
        except Exception as e:
            rollback_errors = []
            for dest, old in reversed(changed):
                try:
                    if old is None:
                        dest.unlink(missing_ok=True)
                    else:
                        dest.write_bytes(old)
                except OSError as rollback_error:
                    rollback_errors.append(f"{dest}: {rollback_error}")
            if rollback_errors:
                raise RuntimeError("恢复中断且回滚未全部成功，请用恢复前安全备份检查：" +
                                   "；".join(rollback_errors)) from e
            raise RuntimeError("恢复写入失败，已回滚本次已替换的文件：" + str(e)) from e
    return {"ok": True, "restored": restored, "safety_backup": safety}


def _main(argv=None):
    ap = argparse.ArgumentParser(description="艾琳 AI 军师本地备份管理")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create"); c.add_argument("--label", default="手动")
    sub.add_parser("list")
    v = sub.add_parser("verify"); v.add_argument("zip", nargs="?")
    r = sub.add_parser("restore"); r.add_argument("zip", nargs="?")
    r.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "create":
            m = create_backup(label=args.label)
            print(json.dumps({"archive": m["archive"], "file_count": m["file_count"]},
                             ensure_ascii=False, indent=1))
        elif args.cmd == "list":
            print(json.dumps(list_backups(), ensure_ascii=False, indent=1))
        elif args.cmd == "verify":
            p = _pick_zip(default_game_dir(), args.zip)
            print(json.dumps(verify_backup(p), ensure_ascii=False, indent=1))
        elif args.cmd == "restore":
            p = _pick_zip(default_game_dir(), args.zip)
            if not args.yes:
                print("需要 --yes 才会恢复。将先校验再自动做一份当前状态安全备份。")
                return 2
            print(json.dumps(restore_backup(p), ensure_ascii=False, indent=1))
    except Exception as e:
        print("ERROR:", e)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
