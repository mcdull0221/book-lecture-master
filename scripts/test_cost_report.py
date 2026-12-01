#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cost_report.py 的增量统计回归测试。

沙箱建在系统临时目录，用 COST_LOG_ROOT 指向它，**不读也不写真实会话日志**。
覆盖：--mark / --since-mark 增量、跨文件去重、--until 纯日期含当天、
--since 的三种时间格式、打点文件缺失、缺省打点路径。

用法：python scripts/test_cost_report.py      全部通过退出 0
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "cost_report.py")

PASS, FAIL = [], []


def check(name, ok, detail=""):
    (PASS if ok else FAIL).append(name)
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, ("  << " + detail) if detail and not ok else ""))


def row(ms, key, prompt, completion=100, cached=0, typ="assistant", name=None):
    d = {
        "timestamp": ms,
        "type": typ,
        "providerData": {
            "rawUsage": {"prompt_tokens": prompt, "completion_tokens": completion,
                         "prompt_tokens_details": {"cached_tokens": cached}},
            "model": "GLM-5.3-Flash",
            "conversationRequestId": "conv-" + key,
            "messageId": "msg-" + key,
        },
    }
    if typ == "function_call":
        d["name"] = name
    return d


def write_jsonl(path, rows):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def run(args, env_root):
    env = dict(os.environ)
    env["COST_LOG_ROOT"] = env_root
    p = subprocess.run([sys.executable, SCRIPT] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def get_requests(out):
    for ln in out.splitlines():
        if ln.startswith("请求 "):
            return int(ln.split()[1])
    return None


def get_prompt(out):
    for ln in out.splitlines():
        if ln.startswith("请求 "):
            seg = ln.split("prompt ")[1].split("  ")[0]
            return int(seg.replace(",", ""))
    return None


def day_ms(s, h=0):
    d = datetime.datetime.strptime(s, "%Y-%m-%d").replace(hour=h)
    return int(d.timestamp() * 1000)


def main():
    BASE = tempfile.mkdtemp(prefix="costtest_")
    try:
        return _run(BASE)
    finally:
        shutil.rmtree(BASE, ignore_errors=True)


def _run(BASE):
    ROOT = os.path.join(BASE, "projects")
    WS = os.path.join(ROOT, "e-vibe-coding-learning")
    MARK = os.path.join(BASE, "mark.json")
    os.makedirs(WS)

    today = datetime.date.today()
    yest = today - datetime.timedelta(days=1)
    Y, T = yest.strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")
    print("沙箱 %s\n昨天=%s 今天=%s\n" % (BASE, Y, T))

    # ---- 1. 开工打点（必须先于造数据，模拟真实时序）
    rc, out = run(["--mark", MARK, "--mark-label", "回归测试", "--workspace", WS], ROOT)
    check("--mark 写入打点文件", rc == 0 and os.path.exists(MARK), out.strip())
    meta = json.load(open(MARK, encoding="utf-8"))
    mark_ms = meta["ts_ms"]
    check("--mark 记录毫秒时间戳与标签", isinstance(mark_ms, int) and meta["label"] == "回归测试", str(meta))

    # ---- 2. 主会话：3 条昨天 + 3 条打点后
    main_file = os.path.join(WS, "session_main.jsonl")
    write_jsonl(main_file, [
        row(day_ms(Y, 10), "y1", 1000), row(day_ms(Y, 11), "y2", 1000), row(day_ms(Y, 12), "y3", 1000),
        row(mark_ms + 1000, "t1", 500), row(mark_ms + 2000, "t2", 600), row(mark_ms + 3000, "t3", 700),
    ])

    # ---- 3. 子 Agent 会话：1 条与主会话重复（t2）+ 1 条新的
    sub_file = os.path.join(WS, "session_sub_agent.jsonl")
    write_jsonl(sub_file, [
        row(mark_ms + 2000, "t2", 600),          # 跨文件重复，应只算一次
        row(mark_ms + 4000, "t4", 800),
    ])

    # ---- 4. 打点之前就存在的旧会话，mtime 拨回昨天（不应被扫描）
    old_file = os.path.join(WS, "session_old.jsonl")
    write_jsonl(old_file, [row(day_ms(Y, 9), "o1", 2000), row(day_ms(Y, 9), "o2", 2000)])
    old_ts = day_ms(Y, 9) / 1000.0
    os.utime(old_file, (old_ts, old_ts))

    print()
    # ---- 5. --since-mark 增量
    rc, out = run(["--since-mark", MARK, "--workspace", WS], ROOT)
    n, p = get_requests(out), get_prompt(out)
    check("--since-mark 只统计打点后的增量（4 条，跨文件去重）", rc == 0 and n == 4, "拿到 %s 条\n%s" % (n, out))
    check("--since-mark prompt 只算增量（2600）", p == 2600, "拿到 %s\n%s" % (p, out))
    check("--since-mark 未把旧会话算进来", p != 4600 and "2,000" not in out.split("按模型")[0], out)
    check("--since-mark 只扫打点后修改的文件",
          "session_old.jsonl" not in out and "session_main.jsonl" in out, out)

    # ---- 6. 对照：单文件全量 = 6 条（含昨天）
    rc2, out2 = run(["--transcript", main_file], ROOT)
    check("对照：单文件全量 = 6 条", rc2 == 0 and get_requests(out2) == 6, out2)

    # ---- 7. --until 纯日期必须含当天（旧实现会返回 0 条）
    rc3, out3 = run(["--transcript", main_file, "--since", Y, "--until", Y], ROOT)
    check("--until YYYY-MM-DD 含当天数据（3 条）", rc3 == 0 and get_requests(out3) == 3, out3)
    check("--until 当天 prompt 合计 3000", get_prompt(out3) == 3000, out3)

    # ---- 8. 精确到秒 + ISO 格式
    rc4, out4 = run(["--transcript", main_file, "--since", "%s 10:30:00" % Y, "--until", "%s 23:59:59" % Y], ROOT)
    check("--since 支持 'YYYY-MM-DD HH:MM:SS'（3→2 条）", rc4 == 0 and get_requests(out4) == 2, out4)
    rc5, out5 = run(["--transcript", main_file, "--since", "%sT11:30:00" % Y, "--until", "%sT23:59:59" % Y], ROOT)
    check("--since 支持 ISO 8601（3→1 条）", rc5 == 0 and get_requests(out5) == 1, out5)

    # ---- 9. 增量 + 显式 since 取较晚者
    rc6, out6 = run(["--since-mark", MARK, "--since", "2020-01-01", "--workspace", WS], ROOT)
    check("--since-mark 与 --since 取较晚者（仍 4 条）", rc6 == 0 and get_requests(out6) == 4, out6)

    # ---- 10. 打点文件缺失
    rc7, out7 = run(["--since-mark", os.path.join(BASE, "nope.json")], ROOT)
    check("打点文件缺失时报错退出 2", rc7 == 2 and "找不到打点文件" in out7, out7)

    # ---- 11. --mark 缺省路径 = 当前工作目录
    cwd_mark = os.path.join(os.getcwd(), ".cost_mark")
    existed = os.path.exists(cwd_mark)
    rc8, out8 = run(["--mark"], ROOT)
    check("--mark 缺省写入工作目录 .cost_mark", rc8 == 0 and os.path.exists(cwd_mark), out8)
    check("--mark 回显含收工命令", "--since-mark" in out8, out8)
    if not existed and os.path.exists(cwd_mark):
        os.remove(cwd_mark)

    print("\n================ 结果 ================")
    print("PASS %d / FAIL %d" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("  未通过：" + f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
