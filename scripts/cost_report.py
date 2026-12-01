#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cost_report.py — 从会话 transcript 统计 token 成本（支持「开工打点 + 增量统计」）

数据来源：jsonl 记录里的 providerData.rawUsage（prompt_tokens / completion_tokens /
prompt_tokens_details.cached_tokens）。按 (conversationRequestId, messageId) 去重，
保证一次 API 请求只算一次（跨文件也去重，子 Agent 单独落盘不会重复计数）。

两种用法
  1) 整份 transcript 全量统计（旧行为）
       python cost_report.py --transcript "<path>/<session>.jsonl"
       python cost_report.py --latest --workspace "<工作目录>"

  2) 开工打点 → 收工读增量（连续学习时唯一正确的用法）
       # 阶段 A 开头，第一件事
       python cost_report.py --mark --label "微观动机与宏观行为"
       # 阶段 G3 验收
       python cost_report.py --since-mark --workspace "<工作目录>"
       # 验收后删掉临时打点文件（不入交付、不入库）
       rm -f .cost_mark

  --since-mark 会扫描 log 根目录下所有「打点之后仍被修改」的 .jsonl（含子 Agent 的
  独立会话文件），只收集 timestamp >= 打点时间的请求，再跨文件去重合并。

时间参数
  --since / --until 同时支持：
    YYYY-MM-DD                      纯日期（--until 自动补到当天 23:59:59.999）
    YYYY-MM-DD HH:MM:SS             精确到秒
    YYYY-MM-DDTHH:MM:SS[.fff][Z]    ISO 8601

输出极简：分模型汇总 + 工具归因 + 上下文膨胀曲线，不打印正文。
基线（2026-11-09，GLM-5.3-Flash 重解《我就是你啊》）：
  114 请求 / prompt 30,474,233 / completion 88,752 / cached 98.9% / 峰值 341,042
优化目标（references/performance-budget.md）：
  ≤40 请求 / prompt ≤3,000,000 / 峰值 ≤100,000
"""

import argparse
import collections
import datetime
import glob
import json
import os
import sys
import time

BASELINE_REQUESTS = 114
BASELINE_PROMPT = 30_474_233
TARGET_REQUESTS = 40
TARGET_PROMPT = 3_000_000
TARGET_PEAK = 100_000

DEFAULT_MARK = ".cost_mark"


# ---------------------------------------------------------------- 时间解析

def parse_time(s, end_of_day=False):
    """把用户输入解析成毫秒时间戳。

    支持 `YYYY-MM-DD` / `YYYY-MM-DD HH:MM:SS` / ISO 8601。
    纯日期且 end_of_day=True 时补到当天 23:59:59.999（修掉 --until 丢当天数据的 bug）。
    """
    if not s:
        return None
    s = s.strip()
    if not s:
        return None

    # 纯日期：按本地零点解析，end_of_day 时补到当天最后一毫秒
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        d = datetime.datetime.strptime(s, "%Y-%m-%d")
        ms = int(d.timestamp() * 1000)
        if end_of_day:
            ms += 24 * 3600 * 1000 - 1  # 00:00:00.000 → 23:59:59.999
        return ms

    # ISO 8601（含 Z / 时区偏移）
    try:
        d = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return int(d.timestamp() * 1000)
    except ValueError:
        pass

    # 常见手写格式兜底
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            d = datetime.datetime.strptime(s, fmt)
            ms = int(d.timestamp() * 1000)
            if end_of_day and fmt in ("%Y/%m/%d",):
                ms += 24 * 3600 * 1000 - 1
            return ms
        except ValueError:
            continue

    raise ValueError("无法解析时间：%r（支持 YYYY-MM-DD、YYYY-MM-DD HH:MM:SS、ISO 8601）" % s)


def fmt_ts(ms):
    return datetime.datetime.fromtimestamp(ms / 1000.0).strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 打点文件

def resolve_mark_path(arg, workspace):
    """--mark / --since-mark 未给值时用工作目录下的 .cost_mark。"""
    if isinstance(arg, str) and arg:
        return arg
    base = workspace if workspace else os.getcwd()
    return os.path.join(base, DEFAULT_MARK)


def write_mark(path, label, workspace):
    ts_ms = int(time.time() * 1000)
    payload = {
        "ts_ms": ts_ms,
        "iso": fmt_ts(ts_ms),
        "label": label or "",
        "workspace": os.path.abspath(workspace) if workspace else os.getcwd(),
    }
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    return payload


def read_mark(path):
    with open(path, encoding="utf-8") as f:
        txt = f.read().strip()
    if not txt:
        raise ValueError("打点文件为空：%s" % path)
    try:
        d = json.loads(txt)
    except json.JSONDecodeError:
        return int(float(txt)), {}
    if isinstance(d, dict):
        if "ts_ms" not in d:
            raise ValueError("打点文件缺少 ts_ms 字段：%s" % path)
        return int(d["ts_ms"]), d
    return int(d), {}


# ---------------------------------------------------------------- 日志发现

def load(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
    return rows


def log_roots():
    """会话日志根目录。

    优先 `COST_LOG_ROOT`（可用 os.pathsep 分隔多个），否则回退各客户端默认位置：
    WorkBuddy / Claude Code / Cursor。只返回真实存在的目录。
    """
    env = os.environ.get("COST_LOG_ROOT")
    if env:
        return [p for p in env.split(os.pathsep) if p]
    home = os.path.expanduser("~")
    cands = [
        os.path.join(home, ".workbuddy", "projects"),
        os.path.join(home, ".claude", "projects"),
        os.path.join(home, ".cursor", "logs"),
    ]
    return [p for p in cands if os.path.isdir(p)] or [cands[0]]


def all_jsonl():
    files = []
    for root in log_roots():
        files += [p for p in glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True)
                  if os.path.getsize(p) > 0]
    return sorted(set(files))


def apply_workspace_hint(files, workspace):
    if not workspace:
        return files
    hint = os.path.basename(os.path.normpath(workspace)).replace(" ", "-").lower()
    if not hint:
        return files
    pref = [p for p in files if hint in p.lower().replace(" ", "-")]
    return pref if pref else files


def find_latest(workspace):
    files = apply_workspace_hint(all_jsonl(), workspace)
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def find_files_since(workspace, mark_ms):
    """扫描打点之后仍被修改过的 .jsonl。

    子 Agent 落在 `<项目>/<会话>/subagents/agent-*.jsonl`，只取「最新一个文件」必然
    漏统计；这里按 mtime 收集全部候选，行级再用 timestamp 过滤一遍。
    mtime 只是「必要条件」的粗筛（文件内容不变就不会写，mtime 一定 >= 最后一条记录），
    所以即便被 touch 刷新产生假阳性，行级过滤也能兜住，只是多读几个文件。
    """
    files = all_jsonl()
    # 2s 容差：覆盖文件系统时间精度与打点/落盘的先后抖动
    cutoff = mark_ms - 2000
    touched = [p for p in files if os.path.getmtime(p) * 1000 >= cutoff]
    return apply_workspace_hint(sorted(touched), workspace)


# ---------------------------------------------------------------- 统计

def collect(rows, model_filter=None, since=None, until=None, fallback_tag=""):
    req = {}
    by_tool = collections.defaultdict(lambda: [0, 0])
    for i, d in enumerate(rows):
        pd = d.get("providerData") or {}
        u = pd.get("rawUsage")
        if not u:
            continue
        ts = d.get("timestamp", 0)
        if since and ts < since:
            continue
        if until and ts > until:
            continue
        m = pd.get("model", "?")
        if model_filter and model_filter not in m:
            continue
        key = (pd.get("conversationRequestId"), pd.get("messageId"))
        if key == (None, None):
            # 缺 id 的记录没法跨文件去重，用来源+序号兜底，避免被折叠成一条
            key = ("__noid__", "%s#%d" % (fallback_tag, i))
        if key not in req:
            req[key] = {
                "ts": ts, "model": m,
                "name": d.get("name") if d.get("type") == "function_call" else "-",
                "p": u.get("prompt_tokens", 0),
                "c": u.get("completion_tokens", 0),
                "k": (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
            }
            if d.get("type") == "function_call":
                by_tool[d.get("name", "?")][0] += 1
                by_tool[d.get("name", "?")][1] += u.get("prompt_tokens", 0)
    return sorted(req.values(), key=lambda x: x["ts"]), by_tool


def collect_files(files, model_filter=None, since=None, until=None):
    """多文件合并 + 跨文件去重（去重键与单文件一致）。"""
    merged = []
    for p in files:
        merged.extend(load(p))
    return collect(merged, model_filter, since, until, fallback_tag=os.path.basename(p) if files else "")


# ---------------------------------------------------------------- 报告

def report(seq, by_tool, label, extra_lines=()):
    if not seq:
        print("FAIL 没有找到带 rawUsage 的请求记录：%s" % label)
        for ln in extra_lines:
            print("  " + ln)
        print("  提示：确认打点时间之后确实跑过请求，或改用 --transcript 直接指定 jsonl")
        return 2
    P = sum(x["p"] for x in seq)
    C = sum(x["c"] for x in seq)
    K = sum(x["k"] for x in seq)
    ps = sorted(x["p"] for x in seq)
    print("会话 %s" % label)
    for ln in extra_lines:
        print("  " + ln)
    print("请求 %d  prompt %s  completion %s  缓存命中 %.1f%%  未缓存 %s"
          % (len(seq), format(P, ","), format(C, ","),
             100.0 * K / P if P else 0, format(P - K, ",")))
    print("单次上下文 最小 %s / 中位 %s / 峰值 %s / 均值 %s"
          % tuple(format(v, ",") for v in
                  (ps[0], ps[len(ps) // 2], ps[-1], P // len(seq))))
    print("prompt : completion = %.0f : 1" % (P / C if C else 0))
    print("请求时间跨度 %s → %s" % (fmt_ts(seq[0]["ts"]), fmt_ts(seq[-1]["ts"])))

    g = collections.defaultdict(lambda: [0, 0, 0])
    for x in seq:
        a = g[x["model"]]
        a[0] += 1
        a[1] += x["p"]
        a[2] += x["c"]
    print("\n按模型")
    for m, a in sorted(g.items(), key=lambda kv: -kv[1][1]):
        print("  %-24s %3d 请求  prompt %12s  completion %8s" %
              (m, a[0], format(a[1], ","), format(a[2], ",")))

    print("\n按工具归因（prompt 消耗 Top 6）")
    tot = sum(a[1] for a in by_tool.values())
    for n, a in sorted(by_tool.items(), key=lambda kv: -kv[1][1])[:6]:
        print("  %-20s %3d 次  %12s  %5.1f%%" %
              (n, a[0], format(a[1], ","), 100.0 * a[1] / tot if tot else 0))

    print("\n上下文膨胀（每 10 次请求一桶）")
    for i in range(0, len(seq), 10):
        b = seq[i:i + 10]
        print("  第 %3d-%3d 次  均值 %s" %
              (i + 1, i + len(b), format(sum(x["p"] for x in b) // len(b), ",")))

    peak = ps[-1]
    print("\n对照预算  请求 %d/%d  prompt %s/%s  峰值 %s/%s  => %s"
          % (len(seq), TARGET_REQUESTS, format(P, ","), format(TARGET_PROMPT, ","),
             format(peak, ","), format(TARGET_PEAK, ","),
             "达标" if (len(seq) <= TARGET_REQUESTS and P <= TARGET_PROMPT
                        and peak <= TARGET_PEAK) else "超预算"))
    print("相对优化前基线：请求 %.0f%% / prompt %.0f%%"
          % (100.0 * len(seq) / BASELINE_REQUESTS, 100.0 * P / BASELINE_PROMPT))
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="讲书解读 token 成本报告（支持 --mark / --since-mark 增量统计）")
    ap.add_argument("--transcript", help="指定单个 jsonl")
    ap.add_argument("--latest", action="store_true", help="自动取最近修改的 jsonl")
    ap.add_argument("--workspace", help="工作目录（用于筛选会话日志、定位默认打点文件）")
    ap.add_argument("--model", help="只统计模型名含此字符串的请求")
    ap.add_argument("--since", help="起始时间：YYYY-MM-DD 或 'YYYY-MM-DD HH:MM:SS' 或 ISO")
    ap.add_argument("--until", help="结束时间：纯日期自动含当天 23:59:59.999")
    ap.add_argument("--mark", nargs="?", const="", default=None, metavar="PATH",
                    help="开工打点：写入当前毫秒时间戳（默认 <工作目录>/.cost_mark）")
    ap.add_argument("--mark-label", "--label", dest="mark_label", default="",
                    help="打点标签，如书名/任务名")
    ap.add_argument("--since-mark", nargs="?", const="", default=None, metavar="PATH",
                    help="读打点文件，只统计打点之后的增量（跨文件去重）")
    ap.add_argument("--out", help="额外输出 JSON 报告")
    a = ap.parse_args()

    # ---- 开工打点，直接返回
    if a.mark is not None:
        mpath = resolve_mark_path(a.mark, a.workspace)
        payload = write_mark(mpath, a.mark_label, a.workspace)
        print("已打点 %s" % mpath)
        print("  时间 %s（ts_ms=%d）%s"
              % (payload["iso"], payload["ts_ms"],
                 "  标签：%s" % payload["label"] if payload["label"] else ""))
        print("  收工用：python scripts/cost_report.py --since-mark --workspace \"%s\""
              % (os.path.abspath(a.workspace) if a.workspace else os.getcwd()))
        return 0

    try:
        since = parse_time(a.since, end_of_day=False)
        until = parse_time(a.until, end_of_day=True)
    except ValueError as e:
        print("FAIL %s" % e)
        return 2

    files = []
    extra = []
    label = ""

    if a.since_mark is not None:
        mpath = resolve_mark_path(a.since_mark, a.workspace)
        if not os.path.exists(mpath):
            print("FAIL 找不到打点文件：%s（先在开工时跑 --mark）" % mpath)
            return 2
        try:
            mark_ms, meta = read_mark(mpath)
        except (ValueError, OSError) as e:
            print("FAIL %s" % e)
            return 2
        since = max([v for v in (since, mark_ms) if v is not None])
        files = find_files_since(a.workspace, mark_ms)
        if not files:
            print("FAIL 打点之后没有新写入的 jsonl（%s）" % mpath)
            print("  要么本次还没发起请求，要么 --workspace 与日志目录对不上")
            return 2
        label = "增量（打点后）%d 个文件" % len(files)
        names = [os.path.basename(p) for p in files]
        shown = ", ".join(names[:4]) + (" … 共 %d 个" % len(names) if len(names) > 4 else "")
        extra = ["打点 %s%s" % (fmt_ts(mark_ms),
                                "（%s）" % meta.get("label") if meta.get("label") else ""),
                 "统计起点 %s" % fmt_ts(since),
                 "扫描文件 %s" % shown]
    else:
        path = a.transcript
        if a.latest or not path:
            path = find_latest(a.workspace)
        if not path or not os.path.exists(path):
            print("FAIL 找不到 transcript，请用 --transcript 指定 jsonl 路径")
            return 2
        files = [path]
        label = os.path.basename(path)

    seq, by_tool = collect_files(files, a.model, since, until)
    rc = report(seq, by_tool, label, extra)

    if a.out and seq:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            json.dump({
                "mode": "since_mark" if a.since_mark is not None else "full",
                "files": files,
                "since": fmt_ts(since) if since else None,
                "until": fmt_ts(until) if until else None,
                "requests": len(seq),
                "prompt": sum(x["p"] for x in seq),
                "completion": sum(x["c"] for x in seq),
                "cached": sum(x["k"] for x in seq),
                "peak": max(x["p"] for x in seq),
                "by_tool": {k: v for k, v in by_tool.items()},
            }, f, ensure_ascii=False, indent=1)
    return rc


if __name__ == "__main__":
    sys.exit(main())
