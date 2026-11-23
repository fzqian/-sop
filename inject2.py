#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""模板注入构建脚本（带自动备份 + 手改保护）

用法:
    python inject2.py             # 正常构建。若检测到成品被手动改过，会先存档再中止，不动成品
    python inject2.py --snapshot  # 只给当前成品存一份 manual 档，不构建、不改文件
    python inject2.py --force     # 强制覆盖。覆盖前仍会完整备份

备份规则（都在 backups/ 下）:
    manual_<时间>_<hash>.html   成品被手动修改过时的存档，永不自动删除
    build_<时间>_<hash>.html    每次覆盖成品前的快照，只保留最近 KEEP 份
    .lastbuild.json             上次构建指纹，用来判断成品有没有被人手改过

判断逻辑:
    成品当前 sha256 == 上次构建记下的 sha256  -> 没人动过，安全覆盖（照常备份）
    两者不一致，或没有构建记录               -> 认为被手改，存 manual 档并要求 --force
"""

import base64
import glob
import hashlib
import json
import os
import re
import sys
import time

try:  # Windows 控制台默认 GBK，避免中文 print 报编码错
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)

SRC = "assets/老师版.tpl.html"
OUT = "企微换号-老师操作版.html"
BACKUP_DIR = "backups"
STAMP = os.path.join(BACKUP_DIR, ".lastbuild.json")
KEEP = 30

FORCE = ("--force" in sys.argv) or ("-f" in sys.argv)
SNAPSHOT = ("--snapshot" in sys.argv) or ("-s" in sys.argv)


def die(msg):
    print("\n[中止] " + msg)
    sys.exit(1)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stamp_now(prefix, digest):
    ts = time.strftime("%Y%m%d-%H%M%S")
    base = os.path.join(BACKUP_DIR, "%s_%s_%s" % (prefix, ts, digest[:8]))
    path, n = base + ".html", 2
    while os.path.exists(path):
        path = "%s(%d).html" % (base, n)
        n += 1
    return path


def copy_to(path):
    with open(OUT, "rb") as s, open(path, "wb") as d:
        for chunk in iter(lambda: s.read(1 << 20), b""):
            d.write(chunk)
    return path


def load_stamp():
    try:
        with open(STAMP, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def prune():
    files = sorted(glob.glob(os.path.join(BACKUP_DIR, "build_*.html")))
    dropped = 0
    for f in files[:-KEEP] if len(files) > KEEP else []:
        try:
            os.remove(f)
            dropped += 1
        except OSError:
            pass
    return dropped


def snapshot_only():
    """只给当前成品存一份 manual 档，不构建、不碰原文件。"""
    if not os.path.exists(OUT):
        die("成品不存在，没什么可存档的：%s" % OUT)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    h = sha256(OUT)
    dup = glob.glob(os.path.join(BACKUP_DIR, "manual_*_%s*.html" % h[:8]))
    if dup:
        print("[跳过] 这份内容已经存过了: %s" % dup[0])
        return
    p = copy_to(stamp_now("manual", h))
    print("[存档] %s  (%d KB)" % (p, os.path.getsize(OUT) // 1024))
    print("       内容 sha256 %s" % h[:16])


def main():
    if SNAPSHOT:
        snapshot_only()
        return

    if not os.path.exists(SRC):
        die("找不到模板 %s" % SRC)

    html = open(SRC, encoding="utf-8").read()
    used = []
    missing = []

    def repl(m):
        name = m.group(1)
        p = "assets/%s.png" % name
        if not os.path.exists(p):
            missing.append(p)
            return m.group(0)
        b64 = base64.b64encode(open(p, "rb").read()).decode()
        used.append((name, len(b64) // 1024))
        return "data:image/png;base64," + b64

    out = re.sub(r"\{\{IMG:([A-Za-z0-9_]+)\}\}", repl, html)

    if missing:
        die("缺图，未写入任何文件：\n  " + "\n  ".join(missing))
    if "{{IMG:" in out:
        die("还有未替换的占位符，未写入任何文件：%d 处" % out.count("{{IMG:"))

    os.makedirs(BACKUP_DIR, exist_ok=True)

    old_sha = sha256(OUT) if os.path.exists(OUT) else None
    stamped = load_stamp().get("out_sha")
    dirty = bool(old_sha) and (old_sha != stamped)

    if old_sha:
        if dirty:
            dup = glob.glob(os.path.join(BACKUP_DIR, "manual_*_%s*.html" % old_sha[:8]))
            saved = dup[0] if dup else copy_to(stamp_now("manual", old_sha))
            print("[保护] 成品当前内容与上次构建记录不一致，判定为手动改过")
            print("       已存档: %s" % saved)
            if not FORCE:
                print("\n       本次不覆盖。确认要用模板重新生成，请加 --force 重跑：")
                print("       python inject2.py --force")
                sys.exit(1)
            print("       已带 --force，继续覆盖")

        bpath = copy_to(stamp_now("build", old_sha))
        print("[备份] %s" % bpath)

    with open(OUT, "w", encoding="utf-8") as f:
        f.write(out)

    new_sha = sha256(OUT)
    with open(STAMP, "w", encoding="utf-8") as f:
        json.dump(
            {
                "out_sha": new_sha,
                "out_size": os.path.getsize(OUT),
                "src_sha": sha256(SRC),
                "images": len(used),
                "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    for n, k in used:
        print("   %s %d KB" % (n, k))
    dropped = prune()
    print("images %d -> file %d KB" % (len(used), os.path.getsize(OUT) // 1024))
    print("sha256 %s" % new_sha[:16])
    print("backups kept %d (pruned %d)" % (
        len(glob.glob(os.path.join(BACKUP_DIR, "build_*.html"))), dropped))


if __name__ == "__main__":
    main()
