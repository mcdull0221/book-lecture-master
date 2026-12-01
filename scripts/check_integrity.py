#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""保护文件完整性校验（check_integrity）

用途
----
本 skill 的**讲书逐字稿管线**（阶段 A–D 及其依赖的参考文档/脚本）必须保持行为稳定。
本脚本对这批「保护文件」做 SHA-256 校验，用来证明导图部分的升级没有误伤讲稿链路。

使用
----
    # 校验（默认行为）：所有保护文件与基线一致则退出码 0，否则 1
    python scripts/check_integrity.py

    # 详情模式：打印每个文件的哈希与状态
    python scripts/check_integrity.py --verbose

    # 重设基线：只有在你**有意**改动保护文件后才这么做
    python scripts/check_integrity.py --update

    # 指定 skill 根目录（默认脚本的上一级目录）
    python scripts/check_integrity.py --root "path/to/book-lecture-master"

说明
----
- 校验只做字节级哈希比对，不修改任何业务文件。
- 若保护文件被有意更新，请先确认讲稿行为一致性回归通过，再执行 `--update` 重设基线。
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

# 讲书逐字稿管线保护清单（不可被导图相关改动波及）
PROTECTED_FILES = [
    "references/chunked-reading.md",
    "references/manuscript-structure.md",
    "references/lecture-style.md",
    "references/mental-models.md",
    "references/obsidian-archive.md",
    "scripts/extract_book.py",
    "scripts/word_count_check.py",
    "scripts/save_to_obsidian.py",
]

BASELINE_NAME = "integrity_baseline.json"


def sha256_of(path):
    """返回文件的 SHA-256 十六进制摘要。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def baseline_path(root):
    return root / "scripts" / BASELINE_NAME


def load_baseline(root):
    p = baseline_path(root)
    if not p.exists():
        return None
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    # 兼容两种可能的键名
    return data.get("files", data)


def do_update(root):
    files = {}
    missing = []
    for rel in PROTECTED_FILES:
        fp = root / rel
        if not fp.exists():
            missing.append(rel)
            continue
        files[rel] = sha256_of(fp)

    if missing:
        print("[ERROR] 以下保护文件不存在，基线未更新：")
        for m in missing:
            print("        - " + m)
        return 1

    payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "algorithm": "sha256",
        "note": "讲书逐字稿管线保护文件的哈希基线；仅在有意改动保护文件并完成回归验证后才可重设。",
        "files": files,
    }
    out = baseline_path(root)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print("[OK] 基线已写入：%s" % out)
    print("     共记录 %d 个保护文件。" % len(files))
    return 0


def do_check(root, verbose=False):
    base = load_baseline(root)
    if base is None:
        print("[ERROR] 未找到基线文件：%s" % baseline_path(root))
        print("        请先执行：python scripts/check_integrity.py --update")
        return 2

    ok, changed, missing, unknown = [], [], [], []

    for rel in PROTECTED_FILES:
        fp = root / rel
        if not fp.exists():
            missing.append(rel)
            continue
        cur = sha256_of(fp)
        exp = base.get(rel)
        if exp is None:
            unknown.append(rel)
        elif cur == exp:
            ok.append(rel)
        else:
            changed.append(rel)

    if verbose:
        for rel in PROTECTED_FILES:
            fp = root / rel
            if rel in missing:
                status = "MISSING"
            elif rel in unknown:
                status = "NO-BASELINE"
            elif rel in changed:
                status = "CHANGED"
            else:
                status = "OK"
            print("  [%-11s] %s" % (status, rel))
            if fp.exists() and status in ("OK", "CHANGED"):
                print("                %s" % sha256_of(fp))
        print("")

    print("保护文件校验：共 %d 个 | 一致 %d | 变更 %d | 缺失 %d | 无基线 %d"
          % (len(PROTECTED_FILES), len(ok), len(changed), len(missing), len(unknown)))

    if changed:
        print("\n[FAIL] 以下保护文件已被修改（讲稿管线可能受影响）：")
        for c in changed:
            print("       - " + c)
    if missing:
        print("\n[FAIL] 以下保护文件缺失：")
        for m in missing:
            print("       - " + m)
    if unknown:
        print("\n[WARN] 以下文件在基线中无记录（基线可能过旧）：")
        for u in unknown:
            print("       - " + u)

    if changed or missing:
        print("\n若这是**有意**改动，请在完成讲稿行为一致性回归后执行：")
        print("    python scripts/check_integrity.py --update")
        return 1

    print("\n[PASS] 讲书逐字稿管线保护文件全部未被修改。")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="校验 book-lecture-master 讲书管线保护文件的完整性（SHA-256）。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--root", default=None,
                    help="skill 根目录（默认取本脚本的上一级目录）")
    ap.add_argument("--update", action="store_true",
                    help="重设基线（仅在有意改动保护文件后使用）")
    ap.add_argument("--verbose", "-v", action="store_true",
                    help="打印每个文件的哈希与状态")
    args = ap.parse_args()

    root = Path(args.root).resolve() if args.root else Path(__file__).resolve().parent.parent

    if not root.exists():
        print("[ERROR] skill 根目录不存在：%s" % root)
        return 2

    if args.update:
        return do_update(root)
    return do_check(root, verbose=args.verbose)


if __name__ == "__main__":
    sys.exit(main())
